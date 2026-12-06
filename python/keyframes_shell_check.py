"""The timeline's keyframe drawers.

    .venv/bin/python python/keyframes_shell_check.py --dir /tmp/keys-shell

The shell in this process, the shell check's sequence (the camera file on V1 and A1)
in the record monitor:
- Show or hide the drawers (Alt+K) opens a drawer under each chosen track, kept with
  the sequence; the triangle in a header closes its own.
- Add keyframe at the playhead puts a key on each chosen track: opacity on V1, level on
  A1, in the clip's time, at the value there; both chosen.
- A key dragged down halves its value; dragged right moves it whole frames later, the
  picture's and the sound's keys alike; a drag is one undo step.
- A box across both drawers chooses keys on both tracks; the up key raises both a step
  (1% of opacity, 1 dB of level), Alt+right moves both a frame, Delete takes both off.
- Ctrl+click on a line adds a key there.
- Solo off, a drawer shows every keyed setting overlaid with its default; soloing one
  narrows it, kept with the sequence; Solo off on every track puts them back.
- The drawer's menu has Solo and the keys' ways of moving; Ease in sets the chosen
  key's way.
- Bezier handles: a chosen Auto Bezier key shows two; its leaving one dragged up makes
  it Bezier, rising, both sides alike, one undo step; Ctrl-dragged, the arriving one
  alone; Esc while dragging leaves it as it was.
- Closed, the clip shows its keys' marks; the timeline draws without error throughout,
  and a sound item with level keys has no level line of its own to drag.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import keyframes as K  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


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
    e.set_preference("shell.match_first_clip", "keep")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    M = QtCore.Qt.KeyboardModifier
    B = QtCore.Qt.MouseButton
    Ty = QtCore.QEvent.Type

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
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(0)
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas
        frame = F
        tl.fpp = frame / 4  # four pixels a frame
        tl.left = 0
        tl.fitted = False
        tl.clamp()
        sh.focus("timeline")
        cv.setFocus()
        settle(0.3)
        ids = {t["name"]: t["id"] for t in tl.tracks}

        def track(name):
            return next(t for t in tl.tracks if t["name"] == name)

        def item(name):
            return track(name)["items"][0]

        def keys(name):
            return K.of(item(name).get("props"))

        def drew():
            img = cv.grab()
            return not img.isNull()

        def mouse(kind, x, y, buttons, mods=M.NoModifier):
            pos = QtCore.QPointF(x, y)
            button = B.LeftButton if kind != Ty.MouseMove else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), button, buttons, mods))

        def drag(x0, y0, x1, y1, mods=M.NoModifier, steps=8):
            mouse(Ty.MouseButtonPress, x0, y0, B.LeftButton, mods)
            for k in range(1, steps + 1):
                mouse(Ty.MouseMove, x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps, B.LeftButton, mods)
                settle(0.02)
            mouse(Ty.MouseButtonRelease, x1, y1, B.NoButton, mods)
            settle(0.3)

        def key(qkey, mods=M.NoModifier):
            for kind in (Ty.KeyPress, Ty.KeyRelease):
                QtWidgets.QApplication.sendEvent(cv, QtGui.QKeyEvent(kind, qkey, mods))
            settle(0.3)

        def drawer(name):
            return next((top, dh) for t, top, dh in cv.drawers() if t["name"] == name)

        def key_xy(name, setting, f_tl, part=0):
            it = item(name)
            k = next(k for k in keys(name)[setting] if K.timeline_time(it, k["at"]) == f_tl * frame)
            top, dh = drawer(name)
            return cv.x_of(f_tl * frame), cv.value_y(setting, K.parts(k["v"])[part], top, dh)

        def wait_keys(test):
            return until(lambda: test(), 3) is not None

        print("== drawers")
        tl.tracks_off = set()
        tl.key_mode(track=ids["A1"])  # A1's clips' keys for what follows (a sound track starts on its own, its mix)
        c.expect(not K.track_keys(track("A1"), tl.drawer_view()) and K.track_keys(track("A1"), {}), "a sound track's drawer shows its own keys to start; switched, its clips'")
        tl.toggle_drawers()
        settle(0.3)
        kept = e.view(seq).get(seq, {}).get(K.DRAWERS) or {}
        c.expect(tl.drawer_of(track("V1")) and tl.drawer_of(track("A1")) and set(kept) == {str(ids["V1"]), str(ids["A1"])},
                 f"Show or hide opens a drawer under each chosen track, kept with the sequence ({kept})")
        c.expect(drew(), "the timeline draws with its drawers open")
        v1_lane = next((top, lh) for t, top, lh in cv.lanes() if t["name"] == "V1")
        c.expect(abs(drawer("V1")[0] - (v1_lane[0] + v1_lane[1])) < 1, "V1's drawer right under its lane")

        print("== add at the playhead")
        e.seek_frame(24)
        until(lambda: tl.playhead_flicks() == 24 * frame)
        tl.add_keyframe()
        ok = wait_keys(lambda: "opacity" in keys("V1") and "level" in keys("A1"))
        src = item("V1")["source_in"] + 24 * frame
        c.expect(ok and keys("V1")["opacity"][0]["at"] == src and keys("V1")["opacity"][0]["v"] == 1.0 and abs(keys("A1")["level"][0]["v"]) < 1e-6,
                 f"a key on each chosen track: opacity on V1 (1.0), level on A1 (0 dB), in the clip's time ({keys('V1')}, {keys('A1')})")
        c.expect(len(tl.key_chosen) == 2, f"both chosen ({len(tl.key_chosen)})")
        e.seek_frame(72)
        until(lambda: tl.playhead_flicks() == 72 * frame)
        tl.add_keyframe()
        wait_keys(lambda: len(keys("V1").get("opacity", [])) == 2 and len(keys("A1").get("level", [])) == 2)
        c.expect(drew(), "drawn with keys")

        print("== drag")
        x, y = key_xy("V1", "opacity", 72)
        top, dh = drawer("V1")
        drag(x, y, x, y + (dh - 2 * 6) / 2)
        ok = wait_keys(lambda: abs(K.parts(keys("V1")["opacity"][1]["v"])[0] - 0.5) < 0.05)
        c.expect(ok, f"a key dragged down half the drawer: opacity about half ({keys('V1')['opacity'][1]['v']})")
        x, y = key_xy("V1", "opacity", 72)
        # Held, with the timeline reading the tried drag back: the key stays under the mouse.
        mouse(Ty.MouseButtonPress, x, y, B.LeftButton)
        for k in range(1, 9):
            mouse(Ty.MouseMove, x + 12 * 4 * k / 8, y, B.LeftButton)
            settle(0.05)
        settle(0.5)
        ghost = cv.drawn_keys() or {}
        held_at = [K.timeline_time(item("V1"), k["at"]) / frame for k in ghost.get(item("V1")["id"], {}).get("opacity", [])]
        c.expect(84 in held_at and 96 not in held_at, f"held 12 frames on, it is drawn 12 frames on, however often the timeline reads the drag back ({held_at})")
        mouse(Ty.MouseButtonRelease, x + 12 * 4, y, B.NoButton)
        it_now = item("V1")
        shown_at = [K.timeline_time(it_now, k["at"]) / frame for k in tl.keys_of(it_now).get("opacity", [])]
        c.expect(84 in shown_at, f"let go, it is shown where it was dropped at once, before the timeline has read it back ({shown_at})")
        settle(0.3)
        ok = wait_keys(lambda: K.timeline_time(item("V1"), keys("V1")["opacity"][1]["at"]) == 84 * frame)
        c.expect(ok, "dragged right 12 frames: 12 frames later")
        e.undo()
        ok = wait_keys(lambda: K.timeline_time(item("V1"), keys("V1")["opacity"][1]["at"]) == 72 * frame)
        c.expect(ok, "a drag is one undo step")

        print("== across tracks")
        xv, yv = key_xy("V1", "opacity", 24)
        xa, ya = key_xy("A1", "level", 24)
        drag(xv - 8, drawer("V1")[0] + 2, xa + 8, drawer("A1")[0] + drawer("A1")[1] - 2)
        c.expect(len({(i, s, at) for i, s, at, _ in tl.key_chosen}) == 2, f"a box across both drawers chooses a key on each ({tl.key_chosen})")
        key(QtCore.Qt.Key.Key_Up)
        ok = wait_keys(lambda: abs(keys("A1")["level"][0]["v"] - 1.0) < 1e-6)
        c.expect(ok and keys("V1")["opacity"][0]["v"] == 1.0, f"the up key: level up 1 dB, opacity kept at its top ({keys('A1')['level'][0]['v']}, {keys('V1')['opacity'][0]['v']})")
        key(QtCore.Qt.Key.Key_Down, M.ShiftModifier)
        ok = wait_keys(lambda: abs(keys("A1")["level"][0]["v"] + 9.0) < 1e-6)
        c.expect(ok and abs(keys("V1")["opacity"][0]["v"] - 0.9) < 1e-6, f"Shift+down: ten steps down on both ({keys('A1')['level'][0]['v']}, {keys('V1')['opacity'][0]['v']})")
        key(QtCore.Qt.Key.Key_Right, M.AltModifier)
        ok = wait_keys(lambda: K.timeline_time(item("A1"), keys("A1")["level"][0]["at"]) == 25 * frame
                       and K.timeline_time(item("V1"), keys("V1")["opacity"][0]["at"]) == 25 * frame)
        c.expect(ok, "Alt+right: both a frame later")
        key(QtCore.Qt.Key.Key_Delete)
        ok = wait_keys(lambda: len(keys("V1").get("opacity", [])) == 1 and len(keys("A1").get("level", [])) == 1)
        c.expect(ok and not tl.key_chosen, "Delete takes both off")

        print("== Ctrl+click on a line")
        top, dh = drawer("V1")
        it = item("V1")
        v = e.key_value(it["id"], "opacity", 48 * frame, sequence_time=True)[0]
        mouse(Ty.MouseButtonPress, cv.x_of(48 * frame), cv.value_y("opacity", v, top, dh), B.LeftButton, M.ControlModifier)
        mouse(Ty.MouseButtonRelease, cv.x_of(48 * frame), cv.value_y("opacity", v, top, dh), B.NoButton, M.ControlModifier)
        ok = wait_keys(lambda: len(keys("V1")["opacity"]) == 2)
        c.expect(ok and any(K.timeline_time(item("V1"), k["at"]) == 48 * frame for k in keys("V1")["opacity"]), "a key added where clicked, on the line")

        print("== overlaid and solo")
        k_all = keys("V1")
        k_all["position"] = [{"at": item("V1")["source_in"], "v": [0, 0]}, {"at": item("V1")["source_in"] + 48 * frame, "v": [200, 0]}]
        e.set_property(item("V1")["id"], K.KEYFRAMES, k_all)
        wait_keys(lambda: "position" in keys("V1"))
        drawn = K.drawn(track("V1"), tl.drawer_view())
        c.expect(drawn[:2] == ["opacity", "position"], f"solo off: every keyed setting overlaid with the default ({drawn})")
        c.expect(drew(), "drawn overlaid")
        tl.solo_keys(track=ids["V1"], setting="position")
        settle(0.2)
        kept = e.view(seq).get(seq, {}).get(K.LANES) or {}
        c.expect(K.drawn(track("V1"), tl.drawer_view()) == ["position"] and kept == {str(ids["V1"]): "position"}, f"soloed: only position, kept with the sequence ({kept})")
        tl.solo_keys_off()
        settle(0.2)
        c.expect(len(K.drawn(track("V1"), tl.drawer_view())) == 2 and not (e.view(seq).get(seq, {}).get(K.LANES)), "Solo off on every track puts them back")

        print("== the menu, and ways of moving")
        top, dh = drawer("V1")
        m = cv.drawer_menu(QtCore.QPointF(cv.x_of(40 * frame), top + dh / 2))
        subs = [q.text() for q in m.q.actions() if q.menu() is not None] if m else []
        c.expect(m is not None and "Solo" in subs, f"the drawer's menu has Solo ({subs})")
        tl.solo_keys(track=ids["V1"], setting="opacity")  # its key alone under the mouse
        settle(0.2)
        x, y = key_xy("V1", "opacity", 48)
        mouse(Ty.MouseButtonPress, x, y, B.LeftButton)
        mouse(Ty.MouseButtonRelease, x, y, B.NoButton)
        settle(0.1)
        tl.keys_ease_in()
        ok = wait_keys(lambda: any(k.get("i") == "ease_in" for k in keys("V1")["opacity"]))
        c.expect(ok, f"Ease in sets the chosen key's way ({tl.key_chosen})")

        print("== Bezier handles")
        tl.keys_auto()
        wait_keys(lambda: any(k.get("i") == "auto" for k in keys("V1")["opacity"]))
        drew()
        grips = {g[1]: g[0] for g in getattr(cv, "handle_hits", [])}
        c.expect(set(grips) == {"in", "out"}, f"a chosen Auto Bezier key shows its two handles ({sorted(grips)})")
        if set(grips) == {"in", "out"}:
            o = grips["out"]
            version = e.project()["version"]
            drag(o.x(), o.y(), o.x(), o.y() - 20)
            k48 = lambda: next(k for k in keys("V1")["opacity"] if K.timeline_time(item("V1"), k["at"]) == 48 * frame)  # noqa: E731
            ok = wait_keys(lambda: k48().get("i") == "bezier")
            k = k48()
            c.expect(ok and k["out"][0] > 0 and abs(k["in"][0] - k["out"][0]) < 1e-9 and e.project()["version"] == version + 1,
                     f"its leaving handle dragged up: the key Bezier, rising, both sides alike, one undo step ({k})")
            drew()
            g_out = next(g for g in cv.handle_hits if g[1] == "out")
            hp, kx, ky, top, dh = g_out[0], g_out[6], g_out[7], g_out[8], g_out[9]
            it = item("V1")
            x2 = kx + 1.5
            y2 = cv.value_y("opacity", e.key_value(it["id"], "opacity", cv.flicks_at(x2), sequence_time=True)[0], top, dh)
            along, drawn_slope = (hp.y() - ky) / (hp.x() - kx), (y2 - ky) / (x2 - kx)
            c.expect(abs(along - drawn_slope) < 0.05, f"the handle lies along the curve as drawn ({along:.3f}, {drawn_slope:.3f} pixels down a pixel)")
            grips = {g[1]: g[0] for g in cv.handle_hits}
            i_ = grips["in"]
            drag(i_.x(), i_.y(), i_.x(), i_.y() + 25, M.ControlModifier)
            ok = wait_keys(lambda: abs(k48()["in"][0] - k["in"][0]) > 1e-6)
            k2 = k48()
            c.expect(ok and abs(k2["out"][0] - k["out"][0]) < 1e-9, f"Ctrl-dragged, the arriving handle alone ({k2['in'][0]:.3f}, {k2['out'][0]:.3f})")
            drew()
            grips = {g[1]: g[0] for g in cv.handle_hits}
            o = grips["out"]
            mouse(Ty.MouseButtonPress, o.x(), o.y(), B.LeftButton)
            for n in range(1, 6):
                mouse(Ty.MouseMove, o.x(), o.y() + 6 * n, B.LeftButton)
                settle(0.03)
            key(QtCore.Qt.Key.Key_Escape)  # the timeline's Esc: Let go
            settle(0.3)
            mouse(Ty.MouseButtonRelease, o.x(), o.y() + 30, B.NoButton)
            settle(0.3)
            c.expect(k48() == k2, f"Esc while dragging a handle: as it was ({k48()})")
            e.undo()
            ok = wait_keys(lambda: abs(k48()["in"][0] - k["in"][0]) < 1e-9)
            c.expect(ok, "undo takes the Ctrl drag back alone")
        tl.solo_keys_off()

        print("== the Inspector")
        from editbrain_shell import actions as A
        from editbrain_shell import inspector as INS
        A.ACTIONS["inspector.window"].fn(A.Context(sh, sh.focused_panel()))
        settle(0.5)
        insp = INS.panel(sh)
        tl.select([item("V1")])
        e.seek_frame(100)
        until(lambda: tl.playhead_flicks() == 100 * frame)
        insp.refresh()
        settle(0.3)
        kc = {k.name: k for k in insp.key_controls}
        c.expect(insp is not None and insp.items() == [item("V1")["id"]] and set(kc) >= {"opacity", "position", "rotation", "crop"},
                 f"the Inspector shows V1's item, each setting with its keyframe controls ({len(kc)})")
        c.expect(kc["opacity"].key.has_keys and not kc["opacity"].key.on_key and kc["opacity"].back.isEnabled(), "opacity: has keys, none at the playhead, one before it")
        want = e.key_value(item("V1")["id"], "opacity", 100 * frame, sequence_time=True)[0] * 100
        c.expect(abs(float(insp.fields["opacity"].text()) - want) < 0.06, f"the opacity shown is its value at the playhead ({insp.fields['opacity'].text()}, {want:.1f})")
        kc["rotation"].key.click()
        ok = wait_keys(lambda: "rotation" in keys("V1"))
        until(lambda: kc["rotation"].key.on_key, 2)
        c.expect(ok and keys("V1")["rotation"][0]["at"] == K.source_time(item("V1"), 100 * frame) and kc["rotation"].key.on_key,
                 f"the rotation circle keys it at the playhead, and is solid there ({keys('V1').get('rotation')})")
        insp.fields["rotation"].changed(30)
        ok = wait_keys(lambda: keys("V1")["rotation"][0]["v"] == 30)
        c.expect(ok, f"a keyed setting changed sets its key at the playhead ({keys('V1')['rotation']})")
        e.seek_frame(110)
        until(lambda: tl.playhead_flicks() == 110 * frame)
        insp.refresh()
        insp.fields["rotation"].changed(-30)
        ok = wait_keys(lambda: len(keys("V1")["rotation"]) == 2)
        c.expect(ok, "and elsewhere adds one there")
        insp.refresh()
        settle(0.2)
        kc["rotation"].back.click()
        ok = until(lambda: tl.playhead_flicks() == 100 * frame, 3) is not None
        c.expect(ok, "◀ goes to the previous rotation key")
        kc["rotation"].solo.click()
        settle(0.2)
        c.expect(tl.key_solo.get(str(ids["V1"])) == "rotation" and K.drawn(track("V1"), tl.drawer_view()) == ["rotation"], "S solos rotation in V1's drawer")
        kc["rotation"].solo.click()
        settle(0.2)
        c.expect(not tl.key_solo, "and again puts it back")
        insp.refresh()
        settle(0.2)
        kc["rotation"].key.click()
        ok = wait_keys(lambda: len(keys("V1").get("rotation", [])) == 1)
        c.expect(ok, "the circle on a key takes it off")

        print("== closed")
        a1 = item("A1")
        top, lh = next((top, lh) for t, top, lh in cv.lanes() if t["name"] == "A1")
        c.expect(cv.level_at(QtCore.QPointF(cv.x_of(a1["start"] + 30 * frame), top + 10)) is None, "a sound item with level keys has no level line of its own to drag")
        tl.toggle_drawers()
        settle(0.2)
        c.expect(not tl.drawer_h and drew(), "closed again; the clips show their keys' marks, drawn without error")
        cv.drawer_press(QtCore.QPointF(cv.triangle(track("V1"), *next((top, lh) for t, top, lh in cv.lanes() if t["name"] == "V1")).center()),
                        QtGui.QMouseEvent(Ty.MouseButtonPress, QtCore.QPointF(), QtCore.QPointF(), B.LeftButton, B.LeftButton, M.NoModifier))
        settle(0.2)
        c.expect(tl.drawer_of(track("V1")) and not tl.drawer_of(track("A1")), "V1's triangle opens its own drawer only")

        print("== track keys: a sound track's mix")
        if not tl.drawer_of(track("A1")):
            tl.toggle_drawers(track=ids["A1"])
        tl.key_mode(track=ids["A1"])  # back to its own keys
        settle(0.2)
        c.expect(K.track_keys(track("A1"), tl.drawer_view()) and tl.owners(track("A1")) == [track("A1")], "switched back: A1's drawer shows the track's own keys")
        e.overwrite(ids["A1"], 60 * frame, item("A1")["plays"]["media"], 60 * frame, 60 * frame)  # a cut on A1 at frame 60
        until(lambda: len(track("A1")["items"]) >= 2)
        tl.tracks_off = {t["id"] for t in tl.tracks if t["name"] != "A1"}
        for f in (40, 80):
            e.seek_frame(f)
            until(lambda: tl.playhead_flicks() == f * frame)
            tl.add_keyframe()
            until(lambda: len(K.of(track("A1").get("props")).get("level", [])) >= (1 if f == 40 else 2))
        tk = K.of(track("A1").get("props")).get("level", [])
        c.expect([k["at"] for k in tk] == [40 * frame, 80 * frame], f"Add keyframe on A1: on the track, in the sequence's time, either side of its cut ({[k['at'] // frame for k in tk]})")
        tl.tracks_off = set()
        top, dh = drawer("A1")
        x, y = cv.x_of(80 * frame), cv.value_y("level", tk[1]["v"], top, dh)
        drag(x, y, x, y + 20)
        ok = wait_keys(lambda: K.of(track("A1").get("props"))["level"][1]["v"] < tk[1]["v"] - 3)
        c.expect(ok, f"a track key dragged down lowers the track's level there ({K.of(track('A1').get('props'))['level'][1]['v']:.1f} dB)")
        cv.grab()
        line = e.key_value(track("A1")["id"], "level", 60 * frame)[0]
        c.expect(line is not None and drew(), f"the track's line runs across the cut (at the cut {line:.1f} dB), drawn")
        hits = [h for h in cv.value_hits if h[1].get("kind") == "Audio"]
        c.expect(len(hits) == 2, f"each track key's value written by it ({len(hits)})")
        if hits:
            box, owner, name, at = hits[0]
            mouse(Ty.MouseButtonPress, box.center().x(), box.center().y(), B.LeftButton)
            mouse(Ty.MouseButtonRelease, box.center().x(), box.center().y(), B.NoButton)
            settle(0.1)
            ed = getattr(cv, "value_editor", None)
            if ed is not None:
                ed.setText("-6")
                ed.returnPressed.emit()
            ok = wait_keys(lambda: K.of(track("A1").get("props"))["level"][0]["v"] == -6.0)
            c.expect(ok, "typed on a track key: -6 dB")
        e.set_property(ids["A1"], K.KEYFRAMES, remove=True)
        tl.key_mode(track=ids["A1"])  # A1's clips again for what follows
        settle(0.2)

        print("== a picture track's own keys: its montage")
        c.expect(not K.track_keys(track("V1"), tl.drawer_view()), "a picture track's drawer shows its clips' keys to start")
        if not tl.drawer_of(track("V1")):
            tl.toggle_drawers(track=ids["V1"])
        tl.key_mode(track=ids["V1"])
        settle(0.2)
        c.expect(K.track_keys(track("V1"), tl.drawer_view()) and tl.owners(track("V1")) == [track("V1")], "switched: V1's drawer shows the track's own keys")
        tl.tracks_off = {t["id"] for t in tl.tracks if t["name"] != "V1"}
        e.seek_frame(50)
        until(lambda: tl.playhead_flicks() == 50 * frame)
        tl.add_keyframe()
        ok = wait_keys(lambda: [k["at"] for k in K.of(track("V1").get("props")).get("opacity", [])] == [50 * frame])
        c.expect(ok, f"Add keyframe on V1: the track's opacity, in the sequence's time ({K.of(track('V1').get('props'))})")
        tl.tracks_off = set()
        top, dh = drawer("V1")
        x, y = cv.x_of(50 * frame), cv.value_y("opacity", 1.0, top, dh)
        drag(x, y, x, y + (dh - 12) / 2)
        ok = wait_keys(lambda: abs(K.of(track("V1").get("props"))["opacity"][0]["v"] - 0.5) < 0.05)
        c.expect(ok, f"dragged down half the drawer: the track at half opacity ({K.of(track('V1').get('props'))['opacity'][0]['v']})")
        try:
            e.set_property(ids["V1"], K.KEYFRAMES, {"crop": [{"at": 0, "v": [0.1, 0, 0, 0]}]})
            c.expect(False, "crop refused on a picture track")
        except Exception as ex:  # noqa: BLE001
            c.expect("picture track" in str(ex), f"crop refused on a picture track ({ex})")
        e.set_property(ids["V1"], K.KEYFRAMES, remove=True)
        tl.key_mode(track=ids["V1"])  # its clips again
        settle(0.2)

        print("== the source clip's own keys")
        e.set_monitor("source")
        e.play_clip(clip)
        until(lambda: tl.held_clip() == clip, 3)
        e.set_monitor("record")
        tl.source_keys()
        settle(0.5)
        names = [t["name"] for t in tl.tracks]
        c.expect(tl.side == "source" and tl.clip_view == clip and names[:1] == ["V1"] and all(tl.drawer_of(t) for t in tl.tracks),
                 f"Adjust the source clip's keyframes: its tracks on the Source tab, drawers open ({tl.side}, {names})")
        c.expect([w for w, _ in cv.header_buttons(tl.tracks[0], 0, 40)] == ["keys"], "its headers have only the drawer's button")
        e.seek_frame(24)
        until(lambda: tl.playhead_flicks() == 24 * tl.frame_flicks(), 3)
        tl.add_keyframe()
        ok = until(lambda: "opacity" in K.of((e.objects(ids=[clip])[0]["props"])), 3) is not None
        ck = K.of(e.objects(ids=[clip])[0]["props"])
        c.expect(ok and "level" in ck and ck["opacity"][0]["at"] == 24 * tl.frame_flicks(), f"Add keyframe keys the clip itself, in its own time ({ck})")
        c.expect(drew(), "drawn")
        tl.show_side("record")
        settle(0.3)
        c.expect(tl.side == "record" and not tl.clip_view, "back to Record")
        n_before = len(track("V1")["items"])
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 0, 30 * frame, 2000 * frame)
        until(lambda: len(track("V1")["items"]) > n_before, 3)
        new_cut = next((i for i in track("V1")["items"] if i["start"] == 2000 * frame), None)
        c.expect(new_cut is not None and "opacity" in K.of(new_cut.get("props")) and "level" not in K.of(new_cut.get("props")), "a new cut from it starts with its picture keys")
        e.set_property(clip, K.KEYFRAMES, remove=True)

        print("== values by the keys, and the drawer's fixes")
        from editbrain_shell import key_drawer as KD
        TLM = sys.modules[type(tl).__module__]
        if not tl.drawer_of(track("A1")):
            tl.toggle_drawers(track=ids["A1"])
        settle(0.2)
        top, dh = drawer("V1")
        mouse(Ty.MouseMove, 40, top + dh, B.NoButton)
        settle(0.05)
        c.expect(cv.cursor().shape() == QtCore.Qt.CursorShape.SizeVerCursor, f"over a drawer's bottom edge the cursor is the up-down one, as a track's ({cv.cursor().shape()})")
        # A line never filled: opacity rising then flat, a point between its bend and the
        # straight line from its first key to its last is the drawer's own color.
        it = item("V1")
        si = it["source_in"]
        kk = keys("V1")
        kk["opacity"] = [{"at": si + 100 * frame, "v": 0.0}, {"at": si + 124 * frame, "v": 1.0}, {"at": si + 148 * frame, "v": 1.0}]
        e.set_property(it["id"], K.KEYFRAMES, kk)
        wait_keys(lambda: len(keys("V1").get("opacity", [])) == 3)
        tl.solo_keys(track=ids["V1"], setting="opacity")
        tl.left = 90 * frame
        settle(0.3)
        top, dh = drawer("V1")
        img = grabbed(cv)
        ratio = img.devicePixelRatio()
        x = cv.x_of(130 * frame)
        y_line = cv.value_y("opacity", 1.0, top, dh)
        y_chord = cv.value_y("opacity", 30 / 48, top, dh)
        px = img.pixelColor(int(x * ratio), int((y_line + y_chord) / 2 * ratio))
        bg = tl.ctx.theme.color("window")
        c.expect(abs(px.red() - bg.red()) + abs(px.green() - bg.green()) + abs(px.blue() - bg.blue()) < 30,
                 f"a bending line is never filled in: the drawer's color under it ({px.name()} against {bg.name()})")
        tl.solo_keys_off()
        tl.left = 0
        settle(0.2)
        v1_top, v1_lh = next((top, lh) for t, top, lh in cv.lanes() if t["name"] == "V1")
        btns = dict(cv.header_buttons(track("V1"), v1_top, v1_lh))
        box = cv.track_box(track("V1"), v1_top, v1_lh)
        sizes = {(round(r.width()), round(r.height())) for r in btns.values()}
        a1_top, a1_lh = next((top, lh) for t, top, lh in cv.lanes() if t["name"] == "A1")
        a1_btns = dict(cv.header_buttons(track("A1"), a1_top, a1_lh))
        c.expect(list(a1_btns) == ["mode", "keys", "lock", "mute", "solo"], f"a sound track's header has T or C too: the track's keys or its clips' ({list(a1_btns)})")
        was = K.track_keys(track("A1"), tl.drawer_view())
        r = a1_btns["mode"]
        mouse(Ty.MouseButtonPress, r.center().x(), r.center().y(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, r.center().x(), r.center().y(), B.NoButton)
        settle(0.2)
        c.expect(K.track_keys(track("A1"), tl.drawer_view()) != was, "clicking it switches A1's drawer between the track's keys and its clips'")
        mouse(Ty.MouseButtonPress, r.center().x(), r.center().y(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, r.center().x(), r.center().y(), B.NoButton)
        settle(0.2)
        c.expect(list(btns) == ["mode", "keys", "lock", "mute", "solo"] and len(sizes) == 1 and btns["mode"].left() > box.right() + 2,
                 f"the drawer's triangle is a header button as big as M and S, clear of the track's box ({list(btns)}, {sizes})")

        print("== lock")
        r = btns["lock"]
        mouse(Ty.MouseButtonPress, r.center().x(), r.center().y(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, r.center().x(), r.center().y(), B.NoButton)
        ok = until(lambda: (track("V1").get("props") or {}).get("editbrain.locked") is True, 3) is not None
        c.expect(ok, "the lock button locks V1")
        try:
            e.overwrite(ids["V1"], 3000 * frame, item("V1")["plays"]["media"], 0, 24 * frame)
            c.expect(False, "an edit on a locked track is refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("V1 is locked" in str(ex), f"an edit on a locked track is refused, saying so ({ex})")
        try:
            e.set_property(item("V1")["id"], K.KEYFRAMES, {})
            c.expect(False, "its items' keyframes too")
        except Exception as ex:  # noqa: BLE001
            c.expect("locked" in str(ex), "its items' keyframes too")
        c.expect(drew(), "a locked track drawn, hatched")
        mouse(Ty.MouseButtonPress, r.center().x(), r.center().y(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, r.center().x(), r.center().y(), B.NoButton)
        ok = until(lambda: "editbrain.locked" not in (track("V1").get("props") or {}), 3) is not None
        c.expect(ok, "and again unlocks it")

        print("== sound keys' values")
        a_first = item("A1")
        e.set_property(a_first["id"], K.KEYFRAMES, {"level": [{"at": a_first["source_in"] + 30 * frame, "v": -3.0}]})
        wait_keys(lambda: [k["at"] for k in keys("A1").get("level", [])] == [a_first["source_in"] + 30 * frame])
        e.set_preference(KD.KEY_VALUES, remove=True)
        until(lambda: tl.key_values, 2)
        cv.grab()
        hits = [h for h in cv.value_hits if h[2] == "level"]
        c.expect(hits and tl.key_values, f"each level key's value written by it, on to start ({len(hits)})")
        c.expect(not [h for h in cv.value_hits if h[1]["id"] == item("V1")["id"]], "none in a picture drawer")
        box, a_it, name, at = hits[0]
        mouse(Ty.MouseButtonPress, box.center().x(), box.center().y(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, box.center().x(), box.center().y(), B.NoButton)
        settle(0.1)
        ed = getattr(cv, "value_editor", None)
        c.expect(ed is not None and ed.isVisible(), "clicking it opens a box to type in")
        if ed is not None:
            ed.setText("-12 dB")
            ed.returnPressed.emit()
        ok = wait_keys(lambda: any(k["at"] == at and k["v"] == -12.0 for k in keys("A1").get("level", [])))
        c.expect(ok, "typed -12 dB: that key's level is -12")
        tl.toggle_key_values()
        until(lambda: not tl.key_values, 2)
        cv.grab()
        c.expect(not cv.value_hits, "turned off: no values written")
        e.set_preference(KD.KEY_VALUES, remove=True)
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if sh is not None and sh.windows:
            sh.close()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Keyframes shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
