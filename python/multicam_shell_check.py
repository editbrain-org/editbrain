"""The multicam grid in the shell (python/editbrain_shell/multicam.py).

    .venv/bin/python python/multicam_shell_check.py --dir /tmp/mcshell

On the sync check's generated shoot, ingested:
- Bin ▸ Clip ▸ Sync…: the Sync panel lists every clip; 1 Check lists what needs an eye,
  2 Apply gives every clip a device, 3 Sync by sound fills the table (camera A at
  10:00:20, the Pi camera's drift, the music not placed, the interview left), Lock locks
  a clip, 4 Make the group.
A cut of the group in the record monitor:
- Sequence ▸ Multicam ▸ Multicam grid: the source monitor shows the tiles, its bar names
  the group and its angles, the layout 9; the timeline names each piece "n · angle".
- Stopped: a number key switches the piece under the playhead, whole; Ctrl+number cuts
  there first; a click on a tile switches too.
- Up opens a preview of another angle (the bar says so); Esc goes back, Enter keeps.
- Playing: a number starts a live pass by itself (the bar says Live pass), another
  switches again; stopping keeps it as a take, one undo step for the whole pass.
- Playing again, Esc drops the pass: the cut as it was.
- Takes… lists the take.
- 4 a page: two pages, the bar's page arrows showing; the grid let go with its ✕.
Clips chosen in a bin:
- Clip ▸ Multicam ▸ By waveform: a multicam of two cameras, each its own angle, lined up by
  their sound, listed in their bin right after the first as a multicam with its length,
  and loaded in the source monitor from there; By in marks lines them up by their marks.
- Clip ▸ Sync ▸ By marks on two cameras is refused, pointing to Clip ▸ Multicam; By
  waveform makes a synced clip of each camera and the recorder's sound, one undo step.
- A multicam has every sound track its angles have. A switch changes the tracks whose
  selectors are on: all on, the sound follows the picture; the sound's off, the picture
  alone; Switch the picture / both set the selectors.
- With a multicam in the source monitor, its Picture and Sound lists: Sound ▸ an angle
  is kept with the group and cut in on the sound tracks whatever the picture; Follows
  the picture puts it back.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check, LAYOUT  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
import sync_check as SC  # noqa: E402

F = SC.F
SEC = SC.SEC
S_TOL = SEC // 48000 * 2  # two samples


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    saved_mc = e.preferences("multicam.")
    sh = None
    try:
        print("== the shoot")
        clips = SC.shoot(e, c, a)
        e.set_preference("multicam.latency_frames", 0)
        e.set_preference("multicam.layout", 9)
        e.set_gang(False)

        print("== in the shell: the Sync panel")
        from PySide6 import QtCore, QtGui, QtWidgets
        from PySide6.QtTest import QTest
        from editbrain_shell import actions as A
        from editbrain_shell import multicam as MC
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)

        def pump(secs=0.3, until=None):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if until is not None and until():
                    return True
                time.sleep(0.01)
            return until() if until is not None else True

        def mon(role):
            return next(m for m in e.status().monitors if m.monitor == {"record": 1, "source": 2}[role])

        def press(key, mods=QtCore.Qt.KeyboardModifier.NoModifier):
            sh.focus("timeline")
            pump(0.1)
            QTest.keyClick(app.focusWidget() or sh.windows[0], key, mods)
            pump(0.3)

        pump(1.0)
        A.run(A.Context(sh, sh.focused_panel()), {"action": "sync.clips", "args": {"clips": []}})
        sp = sh.widgets["sync"].instance if "sync" in sh.widgets else None
        c.expect(sp is not None and pump(2.0, lambda: sp.table.topLevelItemCount() == len(clips)),
                 f"Sync…: the panel lists every clip ({sp and sp.table.topLevelItemCount()} of {len(clips)})")

        def step(key, secs=120):
            sp.steps[key].click()
            return pump(secs, lambda: sp.busy is None and not sp.poll.isActive())

        # What it works on, and how it is listed.
        import sys as _sys
        SY = _sys.modules[type(sp).__module__]
        shown = [sp.table.topLevelItem(i).text(0) for i in range(sp.table.topLevelItemCount())]
        want = [x["name"] for x in sorted(e.sync_map(sources=True)["clips"], key=lambda x: x["order"])]
        c.expect(shown == want and len(shown) == len(clips), f"the table is in take order as the engine gives it, a take's clips together ({shown})")
        slates = {n: e.add_clip(n, e.object(clips[next(iter(clips))])["props"]["editbrain.tracks"][0]["media"]) for n in ("3-12G_2 B", "3-2A_1 A", "3-12G_2 A", "3-12G_10 A", "3-2A_1 B")}
        got = [x["name"] for x in sorted(e.sync_map(list(slates.values()), sources=True)["clips"], key=lambda x: x["order"])]
        c.expect(got == ["3-2A_1 A", "3-2A_1 B", "3-12G_2 A", "3-12G_2 B", "3-12G_10 A"], f"take order: scene, setup and take as numbers, then the camera's letter ({got})")
        for _ in slates:
            e.undo()
        many = SY.MANY
        SY.MANY = 2
        sp.set_clips([])
        pump(3.0, lambda: sp.every is not None and sp.counting is None)
        c.expect(sp.table.topLevelItemCount() == 0 and "no clips chosen" in sp.scope.text() and "Use the chosen clips" in sp.scope.text(),
                 f"a project of many clips, none chosen: none listed, and it says how to choose ({sp.scope.text()!r})")
        sh.answers.append(None)
        sp.run_step("check")
        c.expect(sp.busy is None and not sh.answers, "a step asks before it takes them all; Cancel: nothing run")
        sp.set_clips(list(clips.values())[:2])
        pump(0.5)
        c.expect(sp.table.topLevelItemCount() == 2 and "2 clips chosen" in sp.scope.text(), f"clips chosen: those alone ({sp.scope.text()!r})")
        sp.take_chosen()
        c.expect("Choose clips in a bin" in sp.status.text(), f"Use the chosen clips with none chosen in the bins says so ({sp.status.text()!r})")
        SY.MANY = many
        sp.set_clips([])
        pump(3.0, lambda: sp.table.topLevelItemCount() == len(clips))
        sp.steps["check"].click()
        c.expect(sp.stop.isEnabled(), "while it looks at the clips it can be canceled")
        sp.cancel()
        pump(60, lambda: sp.busy is None)
        c.expect(sp.status.text().startswith("Canceled") and sp.report is None, f"Cancel: stopped between clips, nothing changed ({sp.status.text()!r})")
        said = []
        sp.run_step("wave")
        pump(240, lambda: (said.append(sp.status.text()) or True) and sp.busy is None and not sp.poll.isActive())
        sm = e.sync_map()
        c.expect("group" in sp.status.text() and sm["groups"] and any(" of " in t for t in said),
                 f"Sync by waveform and group: looked at (saying how far), lined up by sound and grouped in one go ({sp.status.text()!r})")
        e.undo()
        pump(0.5)
        sm = e.sync_map()
        c.expect(not sm["groups"] and not any(x.get("device") for x in sm["clips"]), f"one undo step takes it all back ({len(sm['groups'])} groups, {sum(1 for x in sm['clips'] if x.get('device'))} with devices)")
        from editbrain_shell import multicam as MCm
        c.expect(MCm.chosen_in_bins(sh) == [], "no clips are chosen in the bins")

        c.expect(step("check") and sp.items.topLevelItemCount() >= 5 and any(sp.items.topLevelItem(i).text(0) == "Warning" for i in range(sp.items.topLevelItemCount())),
                 f"1 · Check the clips: what needs an eye listed, warnings first among them ({sp.items.topLevelItemCount()} items; {sp.status.text()!r})")
        c.expect(step("apply") and all(e.sync_map()["clips"][i].get("device") for i in range(len(clips))), f"2 · Apply devices and roles: every clip a device ({sp.status.text()!r})")
        c.expect(step("solve") and "placed" in sp.status.text(), f"3 · Sync by sound ({sp.status.text()!r})")
        rows = {sp.table.topLevelItem(i).text(0): sp.table.topLevelItem(i) for i in range(sp.table.topLevelItemCount())}
        c.expect(rows["a_1"].text(2) == "10:00:20.000" and rows["c"].text(3).startswith("+1") and rows["c"].text(3).endswith("ppm") and "not placed" in rows["music"].text(5)
                 and "self-synced" in rows["self"].text(5),
                 f"the table: camera A at 10:00:20, the Pi camera's drift, the music not placed, the interview left ({[(n, r.text(2), r.text(3), r.text(5)) for n, r in rows.items()]})")
        rows["b"].setSelected(True)
        pump(0.2)
        before = sp.table.topLevelItemCount()
        sp.do_lock()
        pump(0.3)
        rows = {sp.table.topLevelItem(i).text(0): sp.table.topLevelItem(i) for i in range(sp.table.topLevelItemCount())}
        c.expect(sp.table.topLevelItemCount() == before and "locked" in rows["b"].text(5) and sp.lock.text() in ("Lock", "Let go"),
                 f"Lock: camera B locked, the table as it was ({rows['b'].text(5)!r})")
        c.expect(step("group") and "group" in sp.status.text(), f"4 · Make the group ({sp.status.text()!r})")
        shots = os.environ.get("MC_SHOTS")  # a look at them: MC_SHOTS=/some/folder
        if shots:
            os.makedirs(shots, exist_ok=True)
            sp.root.window().resize(1500, 900)
            pump(0.5)
            sp.root.grab().save(os.path.join(shots, "sync_panel.png"))

        sm = e.sync_map()
        grp = max(sm["groups"], key=lambda g: len(g["angles"]))
        group = grp["id"]
        devs = {d["id"]: d["name"] for d in sm["devices"]}
        by_device = {devs[x["device"]]: x["name"] for x in grp["angles"]}
        names = {k: by_device.get(k) or next(v for d, v in by_device.items() if d.startswith(k.split("-")[0] + "-")) for k in ("GH5-2222", "E-5555", "F-6666", "pi-cam-3")}
        angles = [x["name"] for x in grp["angles"]]
        seq = e.add_sequence("multicam shell", SC.RATE)
        v1 = e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, group, ["V1"], 30 * SEC, 1440 * F, 0)
        it = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"][0]
        e.switch_angle(it["id"], names["pi-cam-3"])
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(100)

        print("== the group in the source monitor")
        # A group loads in the source monitor like a clip (a double-click in a bin), is
        # marked there and cut from as one (it loaded nothing).
        e.set_monitor("source")
        e.play_clip(group)
        pump(0.6)
        src = next(m for m in e.status().monitors if m.active)
        c.expect(src.clip == group and src.session_open and src.end_frame > 0, f"the group loads in the source monitor ({src.clip == group}, {src.end_frame} frames)")
        at0 = src.frame
        e.play()
        pump(1.0)
        e.pause()
        pump(0.3)
        c.expect(next(m for m in e.status().monitors if m.active).frame > at0, "and plays")
        e.set_marks(group, 40 * SEC, 41 * SEC)
        e.set_monitor("record")
        before_end = max(i["start"] + i["dur"] for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"])
        e.seek_frame(round(before_end / F))
        pump(0.4)
        sh.focus("timeline")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.overwrite")
        pump(0.6)
        new = [i for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"] if i["start"] >= before_end]
        c.expect(len(new) == 1 and new[0]["source"].get("Clip", {}).get("clip") == group and abs(new[0]["source_in"] - 40 * SEC) < F and abs(new[0]["dur"] - SEC) <= F,
                 f"marked in the source monitor and cut in: a piece of the group, from the mark ({[(i['source'], i['source_in'] / SEC, i['dur'] / SEC) for i in new]})")
        def group_now():
            o = next(iter(e.objects(ids=[group])))
            an = [x["name"] for x in o["props"]["editbrain.angles"]]
            return an, o["props"].get("editbrain.default_angle") or an[0]
        an, first = group_now()
        c.expect((new[0].get("props") or {}).get("editbrain.angle") == first, f"the piece keeps the angle the source monitor showed ({(new[0].get('props') or {}).get('editbrain.angle')!r}, {first!r})")
        e.undo()
        pump(0.4)

        print("== the source monitor's angle")
        # Up and Down with the keys in the source monitor turn the group to another angle:
        # what it shows, what it shows the next time, and what an edit cuts in.
        sh.focus("source")
        pump(0.2)
        secs = lambda m: m.frame * m.rate_den / m.rate_num  # noqa: E731  (angles may differ in rate: the time is what stays)
        time0 = secs(mon("source"))
        QTest.keyClick(app.focusWidget() or sh.windows[0], QtCore.Qt.Key.Key_Down)
        pump(0.8)
        nxt = an[(an.index(first) + 1) % len(an)]
        c.expect(group_now()[1] == nxt and mon("source").clip == group and abs(secs(mon("source")) - time0) <= 0.05,
                 f"Down in the source monitor: the next angle, at the same time ({group_now()[1]!r}, wanted {nxt!r}; {secs(mon('source')):.3f} s, was {time0:.3f})")
        e.set_monitor("record")
        sh.focus("timeline")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.overwrite")
        pump(0.6)
        new = [i for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"] if i["start"] >= before_end]
        c.expect(len(new) == 1 and (new[0].get("props") or {}).get("editbrain.angle") == nxt, f"cut in then: the piece plays that angle ({[(i.get('props') or {}).get('editbrain.angle') for i in new]})")
        tl = sh.widgets["timeline"].instance
        pump(0.5)
        gname = next(iter(e.objects(ids=[group])))["props"].get("editbrain.name", "")
        shown_name = next((tl.name_of(i) for t in tl.tracks if t["id"] == v1 for i in t["items"] if i["id"] == new[0]["id"]), None)
        c.expect(shown_name == f"{gname} · {nxt}", f"the timeline names the piece by its group and its angle ({shown_name!r})")
        # Its pictures are its angle's clip's, in that clip's time.
        angle_clip = (next(i for t in tl.tracks if t["id"] == v1 for i in t["items"] if i["id"] == new[0]["id"]).get("angle_clip") or {}).get("clip")
        was_thumbs, tl.thumbs = tl.thumbs, "head"
        img = QtGui.QImage(400, 80, QtGui.QImage.Format.Format_ARGB32)
        qp = QtGui.QPainter(img)
        piece = next(i for t in tl.tracks if t["id"] == v1 for i in t["items"] if i["id"] == new[0]["id"])
        # (Where its angle's clip has picture: this camera may not have been rolling yet
        # at the marks; before its clip starts nothing is asked.)
        tl.canvas.paint_thumbs(qp, piece, QtCore.QRectF(tl.canvas.x_of(piece["start"]), 0, 300, 60))
        before_start = piece["source_in"] + (piece.get("angle_clip") or {}).get("offset", 0) < 0
        nothing_before = not tl.thumb_wants if before_start else True
        tl.canvas.paint_thumbs(qp, dict(piece, angle_clip={"clip": angle_clip, "offset": 0}), QtCore.QRectF(tl.canvas.x_of(piece["start"]), 0, 300, 60))
        qp.end()
        tl.thumbs = was_thumbs
        asked = {k[0] for k in list(tl.thumb_wants) + list(tl.thumb_cache)}
        c.expect(angle_clip and angle_clip in asked and group not in asked and nothing_before,
                 f"its pictures are asked of its angle's clip, none before that clip starts ({angle_clip} in {sorted(asked)[:6]}; {nothing_before})")
        # A piece's right-click ▸ Angle switches it; Up in the source monitor goes back.
        A.run(A.Context(sh, sh.focused_panel()), {"action": "multicam.piece_angle", "args": {"sequence": seq, "start": new[0]["start"], "end": new[0]["start"] + new[0]["dur"], "angle": first}})
        pump(0.5)
        got = [(i.get("props") or {}).get("editbrain.angle") for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"] if i["start"] >= before_end]
        c.expect(got == [first], f"a piece's right-click ▸ Angle switches it ({got})")
        e.undo()
        e.undo()
        pump(0.4)
        sh.focus("source")
        pump(0.2)
        QTest.keyClick(app.focusWidget() or sh.windows[0], QtCore.Qt.Key.Key_Up)
        pump(0.8)
        c.expect(group_now()[1] == first, f"Up: the angle before ({group_now()[1]!r})")
        group_menu = MC.source_group(sh)
        c.expect(group_menu is not None and group_menu[0] == group and group_menu[2] == first, f"the monitor's right-click offers the group's angles, the one shown ticked ({group_menu})")
        print("== every angle at once in the source monitor")
        ctx_ = lambda: A.Context(sh, sh.focused_panel())  # noqa: E731
        e.set_monitor("source")
        sh.focus("source")
        pump(0.3)
        t_before = secs(mon("source"))
        import numpy as np
        one = np.frombuffer(e.read_pixels(0, 0, mon("source").canvas_width, mon("source").canvas_height, originals=True), np.float32)
        one_mean = float(one.reshape(-1, 4)[:, :3].mean())
        angles_button = sh.widgets["source"].instance.hdr["angles"]
        c.expect(pump(2.0, lambda: angles_button.isVisibleTo(sh.windows[0])) and not angles_button.isChecked(),
                 "with a group loaded, the source monitor's header has Every angle at once, first, not lit")
        A.run(ctx_(), "multicam.source_grid")
        sbar = sh.widgets["source"].instance.multicam_bar
        c.expect(pump(2.0, lambda: angles_button.isChecked()), "lit while the angles are shown in tiles")
        g = e.multicam_grid()
        c.expect(pump(3.0, lambda: sbar.isVisible()) and g.get("open") and g.get("source") and g.get("group") == group
                 and len(g.get("tiles") or []) == min(len(an), 9) and g.get("shown") == first,
                 f"Show every angle at once: the group's tiles in the source monitor, the angle shown outlined ({g.get('open')}, {len(g.get('tiles') or [])} tiles of {len(an)}, shown {g.get('shown')!r})")
        ms = mon("source")
        c.expect(ms.clip == group and not ms.ganged and abs(secs(ms) - t_before) <= 0.05, f"still the group, where it was, not ganged ({ms.clip == group}, {ms.ganged}, {secs(ms):.3f} s, was {t_before:.3f})")
        at0 = ms.frame
        e.play()
        pump(1.0)
        e.pause()
        pump(0.3)
        c.expect(mon("source").frame > at0, "and it plays")
        MC.key(sh, "2")
        pump(0.6)
        # The picture itself, from the engine: more than one tile has picture in it.
        import numpy as np
        e.set_monitor("source")
        pump(0.3)
        msz = mon("source")
        cw, ch = msz.canvas_width, msz.canvas_height
        px = np.frombuffer(e.read_pixels(0, 0, cw, ch, originals=True), np.float32).reshape(ch, cw, 4)
        lit = []
        for t_ in e.multicam_grid().get("tiles") or []:
            x, y, w_, h_ = t_["rect"]
            part = px[int((y + h_ * 0.2) * ch):int((y + h_ * 0.7) * ch), int((x + w_ * 0.2) * cw):int((x + w_ * 0.8) * cw), :3]
            lit.append(round(float(part.mean()), 3))
        c.expect(sum(1 for v in lit if v > 0.02) >= 2, f"the tiles have their cameras' pictures (each tile's middle, mean: {lit}; the whole {float(px[..., :3].mean()):.4f}, at frame {msz.frame} of {msz.end_frame}, canvas {cw}x{ch}; one angle alone before: {one_mean:.4f})")
        if shots:
            QtGui.QImage((np.clip(px[..., :3], 0, 1) * 255).astype(np.uint8).tobytes(), cw, ch, cw * 3, QtGui.QImage.Format.Format_RGB888).save(os.path.join(shots, "source_grid_picture.png"))
        c.expect(group_now()[1] == an[1] and e.multicam_grid().get("shown") == an[1] and mon("source").clip == group, f"2: the second tile's angle is the one shown ({group_now()[1]!r}, {e.multicam_grid().get('shown')!r})")
        e.set_marks(group, 40 * SEC, 41 * SEC)
        e.set_monitor("record")
        e.seek_frame(round(before_end / F))
        pump(0.4)
        sh.focus("timeline")
        A.run(ctx_(), "editbrain.overwrite")
        pump(0.6)
        new = [i for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"] if i["start"] >= before_end]
        c.expect(len(new) == 1 and new[0]["source"].get("Clip", {}).get("clip") == group and (new[0].get("props") or {}).get("editbrain.angle") == an[1],
                 f"an edit from it cuts in the group, on that angle ({[(i['source'], (i.get('props') or {}).get('editbrain.angle')) for i in new]})")
        e.undo()
        pump(0.4)
        c.expect(e.multicam_grid().get("open") and MC.state(sh) is not None, "the tiles stay through the edit")
        e.set_monitor("source")
        sh.focus("source")
        t_before = secs(mon("source"))
        angles_button.click()  # the header's button, as the right-click's entry and the menu's
        pump(0.6)
        ms = mon("source")
        c.expect(not angles_button.isChecked(), "the header's button puts it back to one angle, and is no longer lit")
        c.expect(not e.multicam_grid().get("open") and MC.state(sh) is None and not sbar.isVisible() and ms.clip == group and abs(secs(ms) - t_before) <= 0.05,
                 f"again: back to one angle, the group where it was ({e.multicam_grid().get('open')}, {ms.clip == group}, {secs(ms):.3f} s)")
        MC.source_angle(ctx_(), angle=first)
        pump(0.5)
        e.set_monitor("record")
        sh.focus("timeline")
        e.seek_frame(100)

        def runs():
            out = []
            for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"]:
                an = (i.get("props") or {}).get("editbrain.angle")
                if out and out[-1][1] == i["start"] and out[-1][2] == an:
                    out[-1] = (out[-1][0], i["start"] + i["dur"], an)
                else:
                    out.append((i["start"], i["start"] + i["dur"], an))
            return [(round(x / F), round(y / F), n) for x, y, n in out]

        print("== the grid")
        pump(1.0)
        A.run(A.Context(sh, sh.focused_panel()), "multicam.grid")
        bar = sh.widgets["source"].instance.multicam_bar
        c.expect(pump(3.0, lambda: bar.isVisible() and mon("source").ganged),
                 f"Multicam grid: the source monitor shows the tiles, ganged, its bar up ({bar.title.text()!r})")
        c.expect((grp.get("name") or "group") in bar.title.text() and f"{len(angles)} angles" in bar.title.text() and bar.layouts[9].isChecked(),
                 f"the bar names the group and its angles, 9 a page ({bar.title.text()!r})")
        if shots:
            pump(1.0)
            sh.widgets["source"].instance.body.grab().save(os.path.join(shots, "grid_monitor.png"))
            sh.windows[0].grab().save(os.path.join(shots, "window.png"))
        tl = sh.widgets["timeline"].instance
        pump(0.5)
        tl_names = [tl.name_of(i) for i in next(t for t in tl.tracks if t["id"] == v1)["items"]]
        pi_key = angles.index(names["pi-cam-3"]) + 1
        c.expect(tl_names and tl_names[0] == f"{gname} · {names['pi-cam-3']}",
                 f"the timeline names a piece by its group and angle ({tl_names[:1]})")

        print("== stopped: switch, cut and switch, click")
        k_b = angles.index(names["GH5-2222"]) + 1
        press(getattr(QtCore.Qt.Key, f"Key_{k_b}"))
        c.expect(runs() == [(0, 1440, names["GH5-2222"])], f"{k_b}: the piece under the playhead switched, whole ({runs()})")
        e.seek_frame(500)
        pump(0.3, lambda: mon("record").frame == 500)
        k_e = angles.index(names["E-5555"]) + 1
        press(getattr(QtCore.Qt.Key, f"Key_{k_e}"), QtCore.Qt.KeyboardModifier.ControlModifier)
        c.expect(runs() == [(0, 500, names["GH5-2222"]), (500, 1440, names["E-5555"])], f"Ctrl+{k_e}: cut at the playhead and switched from there ({runs()})")
        pic = sh.widgets["source"].instance.body.picture
        k_f = angles.index(names["F-6666"]) + 1
        t = next(x for x in MC.state(sh)["grid"]["tiles"] if x["key"] == k_f)
        w, h = pic.width(), pic.height()
        s = min(w / 16, h / 9)
        x0, y0 = (w - 16 * s) / 2, (h - 9 * s) / 2
        pos = QtCore.QPoint(int(x0 + (t["rect"][0] + t["rect"][2] / 2) * 16 * s), int(y0 + (t["rect"][1] + t["rect"][3] / 2) * 9 * s))
        QTest.mouseClick(pic, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, pos)
        pump(0.5)
        c.expect(runs() == [(0, 500, names["GH5-2222"]), (500, 1440, names["F-6666"])], f"a click on tile {k_f} switched the piece under the playhead ({runs()})")

        print("== stepping with a preview")
        before = runs()
        press(QtCore.Qt.Key.Key_Up)
        p = (MC.state(sh) or {}).get("preview")
        c.expect(p and "Preview" in bar.live.text() and runs()[-1][2] == p["preview"], f"Up: a preview of {p and p['preview']}, the bar says so ({bar.live.text()!r})")
        press(QtCore.Qt.Key.Key_Escape)
        c.expect(runs() == before and not MC.state(sh).get("preview"), "Esc: back as it was")
        press(QtCore.Qt.Key.Key_Down)
        p = MC.state(sh).get("preview")
        press(QtCore.Qt.Key.Key_Return)
        c.expect(p and runs()[-1][2] == p["preview"] and not MC.state(sh).get("preview"), f"Down then Enter: {p and p['preview']} kept")
        e.undo()

        print("== playing: a live pass")
        e.seek_frame(0)
        pump(0.3, lambda: mon("record").frame == 0)
        before = runs()
        e.play()
        c.expect(pump(2.0, lambda: mon("record").playing and mon("record").frame > 30), "the cut plays")
        k_pi = pi_key
        press(getattr(QtCore.Qt.Key, f"Key_{k_pi}"))
        c.expect(bool(MC.state(sh).get("pass")) and "Live pass" in bar.live.text(), f"a number while playing starts a live pass by itself ({bar.live.text()!r})")
        pump(0.6)
        press(getattr(QtCore.Qt.Key, f"Key_{k_b}"))
        pump(0.4)
        e.pause()
        c.expect(pump(2.0, lambda: not MC.state(sh).get("pass")), "stopping ends the pass")
        after = runs()
        tk = e.takes(seq)["takes"]
        ev = [x["angle"] for x in (tk[0].get("events") or [])] if tk else []
        pairs = list(zip(after, after[1:]))
        c.expect(len(tk) == 1 and ev == [names["pi-cam-3"], names["GH5-2222"]] and any(x[2] == names["pi-cam-3"] and y[2] == names["GH5-2222"] for x, y in pairs),
                 f"kept as a take of its two switches, cut in as pressed ({ev}; {after})")
        e.undo()
        c.expect(runs() == before, "the whole pass undoes as one step")
        e.redo()
        kept = runs()
        e.seek_frame(0)
        e.play()
        pump(2.0, lambda: mon("record").playing and mon("record").frame > 30)
        press(getattr(QtCore.Qt.Key, f"Key_{k_e}"))
        pump(0.3)
        press(QtCore.Qt.Key.Key_Escape)
        c.expect(pump(2.0, lambda: not mon("record").playing) and runs() == kept and len(e.takes(seq)["takes"]) == 1,
                 f"Esc during a pass drops it and stops: the cut as it was ({runs()})")

        print("== range switch, letting go keeps, latency")
        e.set_marks(seq, mark_in=200 * F, mark_out=400 * F)
        pump(2.0, lambda: sh.monitor_states["record"].mark_out == 400 * F)
        press(getattr(QtCore.Qt.Key, f"Key_{k_e}"), QtCore.Qt.KeyboardModifier.ShiftModifier)
        r = runs()
        c.expect((200, 400, names["E-5555"]) in r, f"Shift+{k_e}: every piece between the marks switched to camera E ({r})")
        e.undo()
        e.set_preference("multicam.release_keeps", True)
        before = runs()
        sh.focus("timeline")
        pump(0.1)
        w = app.focusWidget() or sh.windows[0]
        QTest.keyPress(w, QtCore.Qt.Key.Key_Down)
        pump(0.3)
        held = (MC.state(sh) or {}).get("preview")
        QTest.keyRelease(w, QtCore.Qt.Key.Key_Down)
        pump(0.3)
        c.expect(held and not MC.state(sh).get("preview") and runs() != before, f"set so, letting go of Down keeps its preview of {held and held['preview']}")
        e.undo()
        e.set_preference("multicam.release_keeps", False)
        lat = MC.Latency(A.Context(sh, sh.focused_panel()))
        lat.show()
        pump(0.2)
        lat.begin()
        n = 0
        t_end = time.perf_counter() + 14
        while lat.timer.isActive() and time.perf_counter() < t_end:
            if len(lat.beats) > n:
                n = len(lat.beats)
                # The tap 125 ms after the beat itself, by the beat's own time: seen by
                # looking every 10 ms and then waited 125 ms more, the taps landed 136
                # to 146 ms after it, as the looking fell, and 146 is 4 frames, not 3
                # (it failed two runs in five once the check's steps before it changed).
                while time.time() < lat.beats[-1] + 0.125:
                    app.processEvents()
                    time.sleep(0.001)
                lat.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Space, QtCore.Qt.KeyboardModifier.NoModifier))  # as it gets them, open modal
            pump(0.01)
        pump(0.3)
        c.expect(lat.frames.value() == 3, f"latency: taps 125 ms after each beat set 3 frames ({lat.text.text()!r})")
        lat.use()
        c.expect(e.preferences("multicam.latency_frames").get("multicam.latency_frames") == 3, "Use it: live switches moved back 3 frames")

        print("== Takes, pages, closing")
        if shots:
            sh.widgets["timeline"].instance.widget.grab().save(os.path.join(shots, "timeline.png"))
        dlg = MC.Takes(A.Context(sh, sh.focused_panel()), seq)
        c.expect(dlg.list.count() == 1 and "Take 1" in dlg.list.item(0).text(), f"Takes… lists the take ({dlg.list.item(0).text()!r})")
        if shots:
            dlg.show()
            pump(0.3)
            dlg.grab().save(os.path.join(shots, "takes.png"))
        dlg.close()
        A.run(A.Context(sh, sh.focused_panel()), "multicam.layout_4")
        pump(1.0)
        c.expect(MC.state(sh)["grid"]["pages"] == 2 and bar.next.isVisible() and bar.page.text() == "1 of 2", f"4 a page: two pages, the arrows shown ({bar.page.text()!r})")
        A.run(A.Context(sh, sh.focused_panel()), "multicam.next_page")
        pump(1.0)
        c.expect(bar.page.text() == "2 of 2" and [t["key"] for t in MC.state(sh)["grid"]["tiles"]] == [5, 6], "the next page: tiles 5 and 6")
        A.run(A.Context(sh, sh.focused_panel()), "multicam.grid")
        c.expect(pump(2.0, lambda: not bar.isVisible() and not mon("source").ganged and not e.multicam_grid()["open"]), "its ✕ lets the grid go")

        print("== Sync mode: picture and sound synced by eye")
        from editbrain_shell import syncmode as SM
        by = {o["props"].get("editbrain.name"): o["id"] for o in e.objects(kinds="editbrain.clip")}
        cam, rec_clip = by["b"], by["recorder"]
        was = mon("record").sequence
        A.run(A.Context(sh, sh.focused_panel()), "sync.mode")
        sb = sh.widgets["timeline"].instance.sync_bar
        m = SM.state(sh)
        SAMPLE = SEC // 48000

        def sound_tracks():
            return sorted((t for t in e.timeline(m["seq"])["tracks"] if t["kind"] == "Audio"), key=lambda t: t["number"])

        def sound_items():  # the dropped sound's: below the picture's scratch tracks
            return [i for t in sound_tracks()[m.get("scratch", 0):] for i in t["items"]]

        def offset_now():  # the sound's clip time at the picture's time 0, as the timeline has them
            pic = next(i for t in e.timeline(m["seq"])["tracks"] if t["kind"] == "Video" for i in t["items"])
            snd = sound_items()[0]
            return snd["source_in"] - snd["start"] + pic["start"] - pic["source_in"] + snd.get("slip", 0) * SAMPLE
        c.expect(m is not None and pump(2.0, lambda: sb.isVisible()) and "Double-click a clip with picture" in sb.text.text(),
                 f"Sync mode on: the bar says step 1 ({sb.text.text()!r})")
        ctx = A.Context(sh, sh.focused_panel())
        SM.double_click(ctx, {"id": cam, "kind": "editbrain.clip"})
        tl = e.timeline(m["seq"])
        v = [i for t in tl["tracks"] if t["kind"] == "Video" for i in t["items"]]
        length = e.clips([cam])[0]["length"]
        CF = SEC * m["rate"][1] // m["rate"][0]  # the picture's frame: Sync mode's sequence is at its rate
        c.expect(mon("record").sequence == m["seq"] and len(v) == 1 and v[0]["start"] == 0 and v[0]["source_in"] == 0 and abs(v[0]["dur"] - length) < CF and "Mark in" in sb.text.text(),
                 f"double-click camera B: all of it in the timeline, end to end ({v[0]['dur'] / SEC if v else 0:.2f} s of {length / SEC:.2f})")
        at = sound_tracks()
        c.expect(m["scratch"] == 1 and at and len(at[0]["items"]) == 1 and at[0]["items"][0]["start"] == 0 and 0 <= v[0]["dur"] - at[0]["items"][0]["dur"] < 5 * CF,
                 f"its own sound with it, on A1 as scratch, as long as the picture ({[(t['number'], len(t['items'])) for t in at]})")
        e.set_marks(m["seq"], mark_in=120 * CF)  # its sync point, 120 frames in
        pump(2.0, lambda: sh.monitor_states["record"].mark_in == 120 * CF)
        SM.double_click(ctx, {"id": rec_clip, "kind": "editbrain.clip"})
        c.expect(pump(2.0, lambda: mon("source").target == rec_clip if hasattr(mon("source"), "target") else True), "double-click the recorder: into the source monitor to mark")
        e.set_marks(rec_clip, mark_in=30 * SEC + 120 * CF)  # the same moment: the recorder started 30 s before camera B
        pump(2.0, lambda: sh.monitor_states["source"].mark_in == 30 * SEC + 120 * CF)
        SM.double_click(ctx, {"id": rec_clip, "kind": "editbrain.clip"})
        snd = sound_items()
        at = sound_tracks()
        c.expect(len(at) == 2 and at[1]["items"] and at[0]["items"] and at[0]["items"][0]["source"] != at[1]["items"][0]["source"],
                 "the recorder drops in below the scratch, on A2, the scratch kept")
        c.expect(snd and snd[0]["start"] == 0 and abs(snd[0]["source_in"] - 30 * SEC) < CF and "Slip" in sb.text.text(),
                 f"double-click it again: the sound drops in with the marks lined up, as much as fits under the picture ({[(i['start'], i['source_in'] / SEC) for i in snd]})")
        before = offset_now()
        press(QtCore.Qt.Key.Key_Period)
        c.expect(offset_now() - before == -CF, f"period slips the sound a frame ({(offset_now() - before) / CF:+.2f} frames)")
        press(QtCore.Qt.Key.Key_Comma)
        press(QtCore.Qt.Key.Key_Period, QtCore.Qt.KeyboardModifier.ShiftModifier)
        q = offset_now() - before
        c.expect(abs(q + CF / 4) < CF / 20, f"Shift+period a quarter frame ({q / CF:+.3f} frames)")
        press(QtCore.Qt.Key.Key_Comma, QtCore.Qt.KeyboardModifier.ShiftModifier)
        c.expect(abs(offset_now() - before) < CF / 50, "and back")
        press(QtCore.Qt.Key.Key_Return)
        made = [o for o in e.objects(kinds="editbrain.clip") if o["props"].get("editbrain.synced_from") == [cam, rec_clip]]
        a1 = next((t for t in made[-1]["props"]["editbrain.tracks"] if t["name"] == "A1"), {}) if made else {}
        rec_off = next(t for t in e.object(rec_clip)["props"]["editbrain.tracks"] if t["name"] == "A1").get("offset", 0)
        c.expect(made and abs(a1.get("offset", 0) - rec_off - before) < S_TOL and abs(before - 30 * SEC) < SEC // 100 and not SM.state(sh)["picture"] and "Double-click a clip with picture" in sb.text.text(),
                 f"Enter: the synced clip made, its sound where it was slipped to (30 s in, the marks' frames aside); the timeline cleared for the next ({(a1.get('offset', 0) - rec_off) / SEC if made else None})")
        A.run(A.Context(sh, sh.focused_panel()), "sync.mode")
        c.expect(pump(2.0, lambda: not sb.isVisible() and mon("record").sequence == was), "Sync mode off: the record monitor has its cut back")

        print("== Clip ▸ Multicam and Clip ▸ Sync, on clips chosen in a bin")
        said = []
        was_say = sh.say
        sh.say = lambda text: (said.append(text), was_say(text))
        a1, cb = by["a_1"], by["b"]
        the_bin = e.add_object("editbrain.bin", {"editbrain.name": "takes", "editbrain.contents": [a1, cb, rec_clip]})
        pump(3.0, lambda: the_bin in sh.widgets["bins"].instance.objects)
        sh.widgets["bins"].instance.open_bin(the_bin)
        pump(3.0, lambda: f"bin-{the_bin}" in sh.widgets and sh.widgets[f"bin-{the_bin}"].instance is not None)
        bn = sh.widgets[f"bin-{the_bin}"].instance
        BN = sys.modules[type(bn).__module__]
        pump(3.0, lambda: len(bn.rows_all) == 3)
        groups = {o["id"] for o in e.objects(kinds="editbrain.multicam")}
        for how, name in (("multicam.make_by_waveform", "by waveform"), ("multicam.make_by_timecode", "by timecode")):
            c.expect(how in A.ACTIONS and how in [x[0] for x in MC.MAKE_MENU], f"Clip ▸ Multicam ▸ {name[0].upper() + name[1:]}")
        from editbrain_shell import activity as ACT
        A.run(ctx, {"action": "multicam.make_by_waveform", "args": {"clips": [a1, cb]}})
        busy = ACT.shell_parts(sh)[0]
        c.expect(sh.lining_up is not None and any("by their sound" in x for x in busy), f"their sound is read and matched in the background, the activity indicator saying so ({busy})")
        c.expect(pump(120, lambda: sh.lining_up is None), "and the shell is free meanwhile, till it is done")
        new = [o for o in e.objects(kinds="editbrain.multicam") if o["id"] not in groups]
        c.expect(len(new) == 1 and new[0]["props"].get("editbrain.name") == "a_1 (mc)" and [x["name"] for x in new[0]["props"]["editbrain.angles"]] == ["a_1", "b"]
                 and new[0]["props"].get("editbrain.lined_up_by") == "audio",
                 f"Multicam by waveform: one made of the two cameras, each its own angle, named for them ({[o['props'] for o in new]}; {said[-1:]})")
        mc = new[0]["id"] if new else 0
        c.expect(e.object(the_bin)["props"]["editbrain.contents"] == [a1, mc, cb, rec_clip], f"listed in their bin, right after the first ({e.object(the_bin)['props']['editbrain.contents']})")
        gap = (e.object(cb)["props"]["editbrain.sync"]["offset"] - e.object(a1)["props"]["editbrain.sync"]["offset"]) / SEC
        c.expect(abs(gap - 10.0) < 0.02, f"lined up by their sound: camera B starts 10 s after camera A ({gap:.3f} s)")
        pump(3.0, lambda: mc in bn.by_id and bn.by_id[mc]["info"].get("length"))
        r = bn.by_id.get(mc, {})
        tracks = next(col for col in BN.BUILT_IN if col.key == "tracks")
        c.expect(r.get("kind") == "editbrain.multicam" and r.get("info", {}).get("length", 0) > 0 and tracks.show(r).startswith("MC · 2 angles"),
                 f"the bin lists it as a multicam, with its length and angles ({r.get('kind')}, {r.get('info', {}).get('length')}, {tracks and r and tracks.show(r)!r})")
        pump(10.0, lambda: e.thumbnails([mc])[0].get("width") or e.thumbnails([mc])[0].get("error"))
        th = e.thumbnails([mc])[0]
        c.expect(not th.get("error") and th.get("width"), f"with its default angle's picture as its own ({th.get('error')!r}, {th.get('pending')})")
        from editbrain_shell import menus as MN
        shown = []
        was_exec = MN.Menu.exec
        MN.Menu.exec = lambda menu, at=None: shown.append(menu)
        try:
            bn.clip_menu(QtCore.QPoint(0, 0), mc)
        finally:
            MN.Menu.exec = was_exec

        def texts(q):
            return [x.text() for x in q.actions() if x.text()]
        top = texts(shown[0].q) if shown else []
        c.expect(shown and "Color" in top and "Stack" in top and "Clip" in top and any(t.startswith("Rename") for t in top) and any(t.startswith("Delete") for t in top),
                 f"its right-click is a clip's: Color, Stack, Clip, Rename, Delete ({top})")
        c.expect("Sync" not in top and "Multicam" not in top and not any(t.startswith("Subclip") for t in top), "less what is for clips with a file of their own: no Sync, no Multicam, no Subclip")
        bn.clip_colour("#3366cc", [mc])
        c.expect(pump(3.0, lambda: (bn.by_id.get(mc, {}).get("props") or {}).get("editbrain.color") == "#3366cc"), "and it takes a color")
        bn.select([mc])
        bn.load_chosen()
        c.expect(pump(3.0, lambda: mon("source").clip == mc), f"and loads it in the source monitor ({mon('source').clip})")
        wv = e.waveform(0, 5 * SEC, 200, clip=mc, clip_track="A1")
        own = e.waveform(0, 5 * SEC, 200, clip=a1, clip_track="A1")
        c.expect(len(wv.max) == 200 and max(wv.max) > 0.01 and list(wv.max) == list(own.max), f"it has a waveform: its first angle's sound, while its sound follows its picture ({max(wv.max):.3f})")
        e.set_property(mc, "editbrain.sound_angle", "b")
        wb = e.waveform(0, 5 * SEC, 200, clip=mc, clip_track="A1")
        e.set_property(mc, "editbrain.sound_angle", remove=True)
        c.expect(list(wb.max) != list(wv.max), "and the other angle's once its sound is taken from there")
        c.expect(e.words(clip=mc).get("words") == [], "its words are its sound's (none here: nothing is transcribed), asked without complaint")
        from editbrain_shell import pages as PGS
        PGS.bring_in(e, text="INT. KITCHEN - DAY #1#\n\nJANE\nHello there.\n")
        added, refused = PGS.add_takes(e, "1", [mc])
        c.expect(added == [mc] and not refused, f"the Page takes it as a take ({added}, {refused})")
        e.undo()
        e.undo()
        from editbrain_shell import words as WD
        bn.select([a1, cb])
        pump(0.3)
        want = [t["media"] for o in e.objects(ids=[a1, cb]) for t in o["props"]["editbrain.tracks"]]
        got = WD.chosen_media(A.Context(sh, bn.ctx._host.panel))
        c.expect(got and set(got) == set(want), f"Clip ▸ Transcript and faces works on the files of the clips chosen in a bin ({len(got)} files)")
        e.set_marks(a1, mark_in=48 * F)
        pump(2.0, lambda: (bn.by_id.get(a1, {}).get("props") or {}).get("editbrain.mark_in") == 48 * F)
        bn.select([a1])
        bn.load_chosen()
        c.expect(pump(3.0, lambda: mon("source").clip == a1 and mon("source").frame == 48), f"a clip with a mark in loads at its mark in ({mon('source').frame})")
        e.set_marks(a1, clear_in=True)
        bn.select([mc])
        bn.load_chosen()
        pump(3.0, lambda: mon("source").clip == mc)
        e.set_marks(a1, mark_in=10 * SEC)
        e.set_marks(cb, mark_in=5 * SEC)
        A.run(ctx, {"action": "multicam.make_by_in", "args": {"clips": [a1, cb]}})
        gap = (e.object(cb)["props"]["editbrain.sync"]["offset"] - e.object(a1)["props"]["editbrain.sync"]["offset"]) / SEC
        c.expect(abs(gap - 5.0) < 1e-6 and len(e.objects(kinds="editbrain.multicam")) == len(groups) + 2, f"Multicam by in marks: lined up by each one's mark in ({gap:.3f} s)")
        said.clear()
        n = len(e.objects(kinds="editbrain.clip"))
        A.run(ctx, {"action": "sync.by_marks", "args": {"clips": [a1, cb]}})
        c.expect(len(e.objects(kinds="editbrain.clip")) == n and said and "both clips have picture" in said[-1] and "Multicam" in said[-1],
                 f"Sync by marks on two cameras: refused, pointing to Clip ▸ Multicam ({said[-1:]})")
        said.clear()
        A.run(ctx, {"action": "sync.by_waveform", "args": {"clips": [a1, cb]}})
        c.expect(len(e.objects(kinds="editbrain.clip")) == n and said and "sound alone" in said[-1], f"Sync by waveform with no clip of sound alone: refused, said ({said[-1:]})")
        told = len(getattr(sh, "told", []))
        A.run(ctx, {"action": "multicam.make_by_waveform", "args": {"clips": [a1, by["music"]]}})
        pump(120, lambda: sh.lining_up is None)
        box = (getattr(sh, "told", []) or [""])[-1]
        c.expect(len(getattr(sh, "told", [])) == told + 1 and box.startswith("Multicam by waveform made nothing.") and ("music:" in box or "a_1:" in box) and "By in marks" in box
                 and len(e.objects(kinds="editbrain.multicam")) == len(groups) + 2,
                 f"a clip whose sound can't be placed: nothing made, and a box says which clip, why, and what to do instead ({box!r})")
        A.run(ctx, {"action": "sync.by_waveform", "args": {"clips": [a1, cb, rec_clip]}})
        pump(120, lambda: sh.lining_up is None)
        made = [o for o in e.objects(kinds="editbrain.clip") if (o["props"].get("editbrain.synced_from") or [None, None])[1] == rec_clip and o["props"]["editbrain.synced_from"][0] in (a1, cb)]
        c.expect(len(e.objects(kinds="editbrain.clip")) == n + 2 and {o["props"]["editbrain.synced_from"][0] for o in made} >= {a1, cb},
                 f"Sync by waveform: each camera's picture and the recorder's sound made a synced clip ({said[-1:]})")
        e.undo()
        c.expect(len(e.objects(kinds="editbrain.clip")) == n, "one undo step for them all")

        print("== a switch changes the tracks whose selectors are on")
        want = sorted({t for x in e.clips([a1, cb]) for t in x.get("tracks") or []})
        got = sorted(e.clips([mc])[0].get("tracks") or [])
        c.expect(got == want and "A1" in got, f"the multicam has every sound track its angles have ({got} of {want})")
        seq2 = e.add_sequence("multicam cut", (24000, 1001))
        tv, ta = e.add_track(seq2, "video", "V1"), e.add_track(seq2, "audio", "A1")
        e.edit_source("overwrite", seq2, mc, ["V1", "A1"], 12 * SEC, 120 * F, 0, patch={"V1": tv, "A1": ta})
        e.set_monitor("record")
        e.play_sequence(seq2)
        e.pause()
        tl = sh.widgets["timeline"].instance
        pump(3.0, lambda: tl.sequence == seq2 and len(tl.tracks) == 2)

        def playing():
            return {t["name"]: [(i.get("props") or {}).get("editbrain.angle") for i in t["items"]] for t in e.timeline(seq2)["tracks"]}
        c.expect(not tl.tracks_off and MC.scope_kind(sh) == "both", f"every selector on, as a sequence starts: a switch changes picture and sound ({MC.scope_kind(sh)})")
        e.switch_range(seq2, 0, 120 * F, "b", MC.scope_of(sh))
        c.expect(playing() == {"V1": ["b"], "A1": ["b"]}, f"the sound follows the picture ({playing()})")
        A.run(ctx, "multicam.scope_video")
        pump(0.3)
        c.expect(tl.tracks_off == {ta} and MC.scope_kind(sh) == "video", f"Switch the picture: the sound tracks' selectors go off ({tl.tracks_off})")
        e.switch_range(seq2, 0, 120 * F, "a_1", MC.scope_of(sh))
        c.expect(playing() == {"V1": ["a_1"], "A1": ["b"]}, f"with the sound's selector off, the picture alone is switched ({playing()})")
        def piece(kind):
            return next(i for t in tl.tracks if t["kind"] == kind for i in t["items"])
        pump(3.0, lambda: tl.multicam_of(piece("Video"))[0] == 0 and tl.picture_angle_over(piece("Audio")) == 0)
        snd, pic = piece("Audio"), piece("Video")
        c.expect(tl.multicam_of(snd)[0] == 1 and tl.picture_angle_over(snd) == 0 and tl.multicam_of(pic)[0] == 0,
                 f"the timeline knows the sound piece plays another angle than the picture over it, to mark it ({tl.multicam_of(snd)[0]}, {tl.picture_angle_over(snd)})")
        over = tl.picture_angles_over(snd)
        c.expect(over == [(snd["start"], snd["start"] + snd["dur"], 0)], f"for as long as it does ({over})")
        e.set_monitor("source")
        e.play_clip(mc)
        e.pause()
        e.set_monitor("record")
        c.expect(pump(3.0, lambda: tl.source_angle == 0 and "A1" in tl.source_names), f"the multicam in the source monitor: its source tracks carry its angle's color ({tl.source_angle}, {tl.source_names})")

        print("== the source monitor's Picture and Sound lists")
        srcmon = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance is not None and h.instance.role == "source")
        pump(3.0, lambda: srcmon.hdr["sound_of"].isVisibleTo(srcmon.hdr["sound_of"].parentWidget()) and "a_1" in srcmon.hdr["picture_of"].text())
        c.expect(srcmon.hdr["picture_of"].text() == "Picture · a_1" and srcmon.hdr["sound_of"].text() == "Sound · follows picture",
                 f"with a multicam there, they say its picture's angle and that the sound follows ({srcmon.hdr['picture_of'].text()!r}, {srcmon.hdr['sound_of'].text()!r})")
        A.run(ctx, {"action": "multicam.source_sound", "args": {"angle": "b"}})
        ok = pump(3.0, lambda: tl.source_sound_angle == 1 and tl.source_angle == 0 and srcmon.hdr["sound_of"].text() == "Sound · b")
        c.expect(ok and e.object(mc)["props"].get("editbrain.sound_angle") == "b",
                 f"Sound ▸ b: kept with the group; the list and the sound tracks' stripes say b, the picture's still a_1 ({srcmon.hdr['sound_of'].text()!r}, {tl.source_sound_angle})")
        seq3 = e.add_sequence("picture and sound apart", (24000, 1001))
        tv3, ta3 = e.add_track(seq3, "video", "V1"), e.add_track(seq3, "audio", "A1")
        e.edit_source("overwrite", seq3, mc, ["V1", "A1"], 12 * SEC, 120 * F, 0, patch={"V1": tv3, "A1": ta3})
        cut = {t["name"]: [(i.get("props") or {}).get("editbrain.angle") for i in t["items"]] for t in e.timeline(seq3)["tracks"]}
        c.expect(cut == {"V1": ["a_1"], "A1": ["b"]}, f"an edit from it cuts in a_1's picture with b's sound ({cut})")
        A.run(ctx, {"action": "multicam.source_sound", "args": {"angle": ""}})
        e.edit_source("overwrite", seq3, mc, ["V1", "A1"], 12 * SEC, 120 * F, 120 * F, patch={"V1": tv3, "A1": ta3})
        cut = {t["name"]: [(i.get("props") or {}).get("editbrain.angle") for i in t["items"]] for t in e.timeline(seq3)["tracks"]}
        c.expect(cut == {"V1": ["a_1", "a_1"], "A1": ["b", "a_1"]} and "editbrain.sound_angle" not in e.object(mc)["props"] and pump(3.0, lambda: srcmon.hdr["sound_of"].text() == "Sound · follows picture"),
                 f"Follows the picture: the next edit's sound is its picture's again ({cut})")
        tl.set_tracks_off({tv, ta})
        try:
            MC.scope_of(sh)
            none = ""
        except RuntimeError as ex:
            none = str(ex)
        c.expect("selector" in none, f"every selector off: a switch says so ({none!r})")
        A.run(ctx, "multicam.scope_both")
        pump(0.3)
        c.expect(not tl.tracks_off and MC.scope_kind(sh) == "both", "Switch both: every selector on again")
    finally:
        try:
            e.pause()
            e.set_gang(False)
        except EngineError:
            pass
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        for k in set(e.preferences("multicam.")) - set(saved_mc):
            e.set_preference(k, remove=True)
        for k, v in saved_mc.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Multicam shell check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
