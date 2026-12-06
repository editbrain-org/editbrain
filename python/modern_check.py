"""Modern's rail and drawers (docs/second-shells.md, shells/modern/).

    .venv/bin/python python/modern_check.py --dir /tmp/modern

- Switched to Modern: the rail in the tool strip's place, a button for the bins and for
  every tool the strip has; the monitors over the timeline.
- A rail button slides its tool's drawer out over what is beside it: nothing beneath
  moves or changes size, and its edge is against the rail's on every step of the slide,
  out and back in.
- Menus: the menus along the top in the Find field's place, the row its height; gone
  after a command, unless pinned (kept for next time).
- The monitors open: no tab over them, each one's name on its picture, its view
  controls in a row under the picture; back in Classic, tabs and headers as before.
- Over a monitor, the screen shows the drawer, not the picture (looked at on screen).
- One drawer out at a time; a lit button clicked again puts its drawer away.
- A tool's own action (its key, the Window menu) opens it in its drawer too.
- While playing, a drawer opens and the picture's pacing holds (no late refresh).
- The outer edge dragged makes the drawer wider; it opens at that width next time,
  each tool's kept apart.
- The drawers are in the layout kept, and come back after a switch away and back.
- Back in Classic: the tool strip again, the rail and drawers gone.
- Which screen is beside another, from the screens' places (as Windows, macOS and X11
  give them; Hyprland's under Hyprland).
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed, logical  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    saved_sizes = e.preferences("modern.")
    sh = None
    try:
        from PySide6 import QtCore, QtGui, QtTest, QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import shells as S
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        from editbrain_shell.shells import modern as MO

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

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)

        seq, clip0 = cut(e, a.dir)
        bin0 = e.add_object("editbrain.bin", {"editbrain.name": "Scene 36", "editbrain.contents": [clip0]})
        e.set_preference(S.FACE_LAYOUTS, remove=True)
        e.set_preference(MO.DRAWER_SIZES, remove=True)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.5)
        win = sh.windows[0]
        strip = win.tool_strip
        M = S.FACES["modern"]

        print("== to Modern")
        run("shell.use_face", name="modern")
        settle(0.8)
        rail = M.rail
        c.expect(sh.face == "modern" and rail is not None and rail.isVisible() and not strip.isVisible(),
                 "the rail in the tool strip's place")
        want = ["bins", "find"] + [k for k, _, _ in MO.TOOLS]
        c.expect(list(rail.buttons) == want, f"a button for the bins, Find and every tool ({len(rail.buttons)} of {len(want)})")
        widths = {rail.widgetForAction(q).width() for q in rail.buttons.values()}
        c.expect(len(widths) == 1, f"every rail button the same width, so a lit one is the same shape whichever it is ({sorted(widths)})")
        c.expect("bins" not in [t["kind"] for p in sh.snapshot()["windows"][0]["pages"] for _, g in L.groups(p["root"]) for t in g["tabs"]]
                 and {"source", "record", "timeline"} <= set(sh.widgets), "the monitors over the timeline, the bins in a drawer")

        print("== the menus")
        top = M.top
        h0, mh = top.height(), win.menuBar().isVisible()
        top.menus.click()
        settle(0.2)
        names = [q.text() for q in top.bar.actions()]
        c.expect(top.showing() and not top.find.isVisible() and "&File" in names and "&Window" in names and top.height() == h0 and not mh,
                 f"Menus: the menus along the top in the Find field's place, the row its height ({len(names)} menus)")
        quit_like = next(q for q in top.bar.actions()[0].menu().actions() if not q.isSeparator())
        top.bar.triggered.emit(quit_like)
        settle(0.1)
        c.expect(not top.showing() and top.find.isVisible(), "a command chosen from them: they go")
        top.menus.click()
        settle(0.1)
        top.pin.click()
        settle(0.2)
        top.bar.triggered.emit(quit_like)
        settle(0.1)
        c.expect(top.showing() and e.preferences(MO.MENU_BAR).get(MO.MENU_BAR) is True, "Pin: they stay after a command, kept for next time")
        top.pin.click()
        settle(0.2)
        top.menus.click()
        settle(0.1)
        c.expect(not top.showing() and not e.preferences(MO.MENU_BAR).get(MO.MENU_BAR), "Unpin, then Menus again: they go")

        print("== the editing buttons in the timeline's tool row")
        side_bar = sh.windows[0].toolbars["side"]
        tl_inst = sh.widgets["timeline"].instance
        first = side_bar.bar.n()["slots"][:7]
        c.expect(side_bar.parked and side_bar in tl_inst.strip.held and first == MO.edit_slots(),
                 f"splice in, overwrite, lift, extract, add edit and quick transition seated first in the timeline's tool row ({first})")
        c.expect("edit_buttons" not in sh.widgets,
                 "with no band of their own between the monitors and the timeline")
        gap = sh.widgets["timeline"].mapTo(sh.windows[0], QtCore.QPoint(0, 0)).y() - (sh.widgets["monitor_buttons"].mapTo(sh.windows[0], QtCore.QPoint(0, 0)).y() + sh.widgets["monitor_buttons"].height())
        c.expect(gap < 40, f"the timeline comes straight after the monitors' buttons ({gap} px between)")

        print("== open monitors")
        from editbrain_shell.shell import Group
        groups = {r: next(g for g in win.findChildren(Group) if g.currentWidget() is sh.widgets[r]) for r in ("source", "record")}
        om = M.open_monitors
        settle(0.6)
        ok_tabs = all(not g.tabBar().isVisible() for g in groups.values())
        rows = {r: sh.widgets[r].modern_row for r in groups}
        pic_bottom = {r: sh.widgets[r].instance.picture.mapTo(win, QtCore.QPoint(0, sh.widgets[r].instance.picture.height())).y()
                      if hasattr(sh.widgets[r].instance, "picture") else 0 for r in groups}
        ok_rows = all(rows[r].isVisible() and groups[r].corner.parent() is rows[r] and rows[r].mapTo(win, QtCore.QPoint(0, 0)).y() >= pic_bottom[r]
                      for r in groups)
        names = {r: sh.widgets[r].modern_name for r in groups}
        ok_names = all(names[r].isVisible() and names[r].text() == groups[r].tabText(0) for r in groups)
        c.expect(ok_tabs and ok_rows and ok_names, f"the monitors with no tab, each name on its picture ({[n.text() for n in names.values()]}), "
                 f"its view controls in a row under it (tabs hidden {ok_tabs}, rows {ok_rows}, names {ok_names})")
        settle(0.3)

        def clean(n):
            """A name's own strip above its letters, as the screen shows it: all its fill."""
            at = n.mapToGlobal(QtCore.QPoint(0, 0))
            scr = n.screen()
            img = logical(scr.grabWindow(0, at.x() - scr.geometry().x(), at.y() - scr.geometry().y(), n.width(), n.height()).toImage())
            fill = sh.theme.color("sunken").name()
            return {QtGui.QColor(img.pixel(x, y)).name() for y in (1, 2) for x in range(8, n.width() - 8)} == {fill}
        # (Looked at until it is so, for two seconds: a name just laid is drawn a moment
        # after; one showing something through it stays that way.)
        until(lambda: all(clean(names[r]) for r in names), 2)
        ok_fill = {r: (not names[r].mask().isEmpty(), clean(names[r])) for r in names}
        c.expect(all(a and b for a, b in ok_fill.values()), f"each name a pill of its own fill, nothing showing through it ({ok_fill})")

        def beneath():
            return {k: sh.widgets[k].geometry() for k in ("source", "record", "timeline")}

        # The near drawers first: the rail on a side with no screen beside it.
        here = win.screen().geometry()
        free = {}
        for side_ in ("left", "right"):  # which side has a screen beside it, as the face sees it
            MO.set_rail_side(A.Context(sh, None), side_)
            settle(0.2)
            free[side_] = M.far_screen(sh) is None
        left_free, right_free = free["left"], free["right"]
        MO.set_rail_side(A.Context(sh, None), "left" if left_free or not right_free else "right")
        settle(0.4)

        def rail_edge():
            """Where a drawer's near edge meets the bars: the inner edge of the rail and the
            tabs beside it."""
            bars = [(b.mapTo(win, QtCore.QPoint(0, 0)).x(), b.width()) for b in (rail, M.tabs)]
            on_right = min(x for x, _ in bars) > win.width() / 2
            return min(x for x, _ in bars) if on_right else max(x + w for x, w in bars)

        def near_edge(dd):
            return dd.geometry().right() + 1 if dd.grows_left else dd.geometry().x()

        print("== a drawer out and in")
        before = beneath()
        edges = []
        d = None

        def watch():
            dd = M.drawers.get("bins")
            if dd is not None and dd.isVisible():
                edges.append(near_edge(dd))
        timer = QtCore.QTimer(interval=5)
        timer.timeout.connect(watch)
        timer.start()
        rail.buttons["bins"].trigger()
        until(lambda: M.drawers.get("bins") is not None and M.drawers["bins"].out >= 1.0)
        d = M.drawers["bins"]
        c.expect(d.is_out() and rail.buttons["bins"].isChecked(), "Bins slides out, its button lit")
        c.expect(d.width() >= d.width_ and near_edge(d) == rail_edge(), f"against the rail ({near_edge(d)} at {rail_edge()})")
        c.expect(beneath() == before, "nothing beneath moved or changed size")
        rail.buttons["bins"].trigger()
        until(lambda: not d.isVisible())
        timer.stop()
        c.expect(len(edges) >= 3 and set(edges) == {rail_edge()}, f"its edge against the rail on every step ({len(edges)} steps, at {sorted(set(edges))})")
        c.expect(not d.isVisible() and not rail.buttons["bins"].isChecked(), "clicked again, it goes back in")

        print("== Find on the rail")
        rail.buttons["find"].trigger()
        until(lambda: M.drawers.get("find") is not None and M.drawers["find"].out >= 1.0)
        fd = M.drawers.get("find")
        fp = sh.widgets["find"].instance if "find" in sh.widgets else None
        c.expect(fd is not None and fd.is_out() and rail.buttons["find"].isChecked() and fp is not None, "Find slides out in a drawer of its own, its button lit")
        name = e.object(clip0)["props"]["editbrain.name"]
        fp.search(name)
        until(lambda: fp.groups or "Nothing" in fp.said.text(), 10)
        titles = [t for t, _ in fp.groups]
        rows = [r for t, rs in fp.groups for r in rs]
        c.expect("Bins" in titles and any(r["clip"] == clip0 for r in rows), f"a clip's name typed finds it, under Bins ({titles}, {fp.said.text()!r})")
        e.set_monitor("record")
        item = next((g.child(k) for g in (fp.list.topLevelItem(i) for i in range(fp.list.topLevelItemCount())) for k in range(g.childCount())
                     if (g.child(k).data(0, QtCore.Qt.ItemDataRole.UserRole) or {}).get("clip") == clip0), None)
        if item is not None:
            fp.list.setCurrentItem(item)
            fp.load(item)
        c.expect(until(lambda: e.status().monitor == 2 and sh.widgets["source"].instance.state_().target == clip0, 5),
                 "a click on a result loads its clip into the source monitor")
        fp.search("zzqx nothing says this")
        c.expect(until(lambda: "Nothing found" in fp.said.text(), 10), f"what nothing matches says so ({fp.said.text()!r})")
        rail.buttons["find"].trigger()
        until(lambda: not fd.isVisible())
        e.set_monitor("record")

        print("== a bin opened from the Bins drawer")
        rail.buttons["bins"].trigger()
        until(lambda: d.out >= 1.0)
        try:
            sh.widgets["bins"].instance.open_bin(bin0)
            settle(0.3)
            opened = f"bin-{bin0}" in sh.widgets and d.content.isAncestorOf(sh.widgets[f"bin-{bin0}"]) and d.content.isAncestorOf(sh.widgets["bins"])
            kept = [t["kind"] for _, g in L.groups((sh.snapshot()["windows"][0].get("drawers") or {}).get("bins") or {"tabs": []}) for t in g["tabs"]]
            c.expect(opened, "the bin opens in the drawer, beside the Bins tree")
            c.expect(set(kept) >= {"bins", "bin"}, f"the drawer kept with the bin open in it ({kept})")
        except Exception as ex:  # noqa: BLE001
            c.expect(False, f"the bin opens in the drawer ({type(ex).__name__}: {ex})")
        rail.buttons["bins"].trigger()
        until(lambda: not d.isVisible())

        print("== over the picture")
        # The drawer is a window of its own over the monitors' (the engine draws into
        # theirs): what the screen shows where it lies over the source monitor is the
        # drawer, not the picture. Looked at on screen: Qt's grab on Windows, macOS and
        # X11; grim under Hyprland (Qt's reads black there), only while the window shows.
        rail.buttons["bins"].trigger()
        until(lambda: d.out >= 1.0)
        settle(0.4)
        over = QtCore.QRect()
        for role in ("source", "record"):  # whichever monitor it lies over (the rail's side decides)
            mon = sh.widgets[role]
            r = d.geometry().intersected(QtCore.QRect(mon.mapTo(win, QtCore.QPoint(0, 0)), mon.size()))
            if r.width() * r.height() > over.width() * over.height():
                over = r
        if over.width() < 8 or over.height() < 8:
            print("  not looked at: the drawer lies over no monitor here")
        else:
            at = QtCore.QPoint(over.center().x(), over.top() + over.height() * 3 // 4)
            want = grabbed(d).pixelColor(d.mapFrom(win, at))
            got = _screen_pixel(win, at)
            if got is None:
                print("  not looked at: the window is not on screen")
            else:
                close = max(abs(want.red() - got.red()), abs(want.green() - got.green()), abs(want.blue() - got.blue())) <= 24
                c.expect(close, f"where it lies over a monitor the screen shows the drawer (drawer {want.name()}, screen {got.name()})")
        rail.buttons["bins"].trigger()
        until(lambda: not d.isVisible())

        print("== one at a time; a tool's own action")
        rail.buttons["bins"].trigger()
        until(lambda: d.out >= 1.0)
        run("window.history")
        h = M.drawers.get("history")
        until(lambda: h is not None and h.out >= 1.0)
        c.expect(h is not None and h.is_out() and not d.isVisible(), "the Undo history's action opens its drawer, the Bins' goes in")
        c.expect(rail.buttons["history"].isChecked() and not rail.buttons["bins"].isChecked(), "the rail lights the one out")

        print("== while playing")
        rail.buttons["history"].trigger()
        until(lambda: not h.isVisible())
        e.set_monitor("record")
        e.seek_frame(0)
        e.play()
        until(lambda: sh.playing)
        settle(0.5)
        p0 = e.status().pacer
        rail.buttons["mixer"].trigger()
        mx = None
        until(lambda: M.drawers.get("mixer") is not None and M.drawers["mixer"].out >= 1.0)
        mx = M.drawers.get("mixer")
        settle(1.0)
        p1 = e.status().pacer
        c.expect(sh.playing and mx is not None and mx.is_out(), "the Mixer's drawer opens while playing")
        c.expect(p1.late_ticks - p0.late_ticks == 0, f"no refresh late meanwhile ({p1.late_ticks - p0.late_ticks} of {p1.ticks - p0.ticks})")
        e.pause()
        until(lambda: not sh.playing)

        print("== the right edge")
        tabs = M.tabs
        c.expect(tabs is not None and list(tabs.buttons) == ["inspector", "colour", "mixer"], "Inspector, Color and Audio as tabs")
        r_at, t_at = rail.mapTo(win, QtCore.QPoint(0, 0)).x(), tabs.mapTo(win, QtCore.QPoint(0, 0)).x()
        on_left = r_at < win.width() / 2
        c.expect(abs((t_at - (r_at + rail.width())) if on_left else (r_at - (t_at + tabs.width()))) <= 2,
                 f"the tabs beside the rail, nearer the picture (rail at {r_at}, tabs at {t_at})")
        right = []

        def watch_right():
            dd = M.drawers.get("inspector")
            if dd is not None and dd.isVisible():
                right.append(near_edge(dd))
        tr = QtCore.QTimer(interval=5)
        tr.timeout.connect(watch_right)
        tr.start()
        tabs.buttons["inspector"].click()
        until(lambda: M.drawers.get("inspector") is not None and M.drawers["inspector"].out >= 1.0)
        ins = M.drawers["inspector"]
        edge_x = rail_edge()
        c.expect(ins.side == "tabs" and tabs.buttons["inspector"].isChecked() and not mx.isVisible(),
                 "Inspector slides out from its tab, its tab lit, the Mixer's drawer in")
        tabs.buttons["inspector"].click()
        until(lambda: not ins.isVisible())
        tr.stop()
        c.expect(len(right) >= 3 and set(right) == {edge_x}, f"its edge against the bars on every step ({len(right)} steps, at {sorted(set(right))}, tabs at {edge_x})")
        rail.buttons["mixer"].trigger()
        until(lambda: mx.out >= 1.0)

        print("== its width")
        w0 = mx.width_
        g = mx.edge.mapToGlobal(QtCore.QPoint(mx.edge.width() // 2, 200))
        QtTest.QTest.mousePress(mx.edge, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, mx.edge.mapFromGlobal(g))
        ev = QtCore.QPointF(mx.edge.mapFromGlobal(g)) + QtCore.QPointF(-120 if mx.grows_left else 120, 0)  # outwards
        mx.edge.mouseMoveEvent(_move(mx.edge, ev))
        QtTest.QTest.mouseRelease(mx.edge, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, ev.toPoint())
        settle(0.3)
        kept = (e.preferences(MO.DRAWER_SIZES).get(MO.DRAWER_SIZES) or {})
        c.expect(mx.width_ > w0 + 100 and kept.get("mixer") == mx.width_ and "bins" not in kept,
                 f"dragging its edge widens it, kept for the Mixer alone ({w0} → {mx.width_}, kept {kept})")
        c.expect(near_edge(mx) == rail_edge(), "still against the rail")

        print("== pinning")
        ins_left = rail.mapTo(win, QtCore.QPoint(0, 0)).x() < win.width() / 2  # the rail's side
        run("modern.pin", tool="inspector")
        settle(0.8)
        pages = sh.snapshot()["windows"][0]
        docked = [t["id"] for pg in pages["pages"] for _, g in L.groups(pg["root"]) for t in g["tabs"] if t["kind"] == "inspector"]
        c.expect(docked and "inspector" not in (pages.get("drawers") or {}) and "inspector" not in M.drawers,
                 f"Pin: the Inspector docked beside the monitors, its drawer gone ({docked})")
        x_ins = sh.widgets[docked[0]].mapTo(win, QtCore.QPoint(0, 0)).x()
        x_src = sh.widgets["source"].mapTo(win, QtCore.QPoint(0, 0)).x()
        c.expect(x_ins < x_src if ins_left else x_ins > x_src, f"on the {'left' if ins_left else 'right'}, next to the rail")
        rail.buttons["bins"].trigger()
        until(lambda: d.out >= 1.0)
        c.expect(sh.widgets[docked[0]].isVisible() and d.is_out(), "it stays while another drawer comes out")
        rail.buttons["bins"].trigger()
        until(lambda: not d.isVisible())
        run("modern.unpin", tool="inspector")
        settle(0.8)
        pages = sh.snapshot()["windows"][0]
        c.expect("inspector" in (pages.get("drawers") or {}) and not M.pinned(sh, "inspector"), "Back into its drawer: out of the layout, in its drawer again")

        print("== a drawer's tab dragged into the window")
        run("window.history")
        settle(0.8)
        lay = sh.snapshot()["windows"][0]
        hid = next(t["id"] for _, g in L.groups((lay.get("drawers") or {})["history"]) for t in g["tabs"])
        c.expect(L.find(sh.snapshot(), hid) is None, "Undo history is in its drawer, not in a page")
        sh.move(hid, {"next_to": "timeline", "zone": "left"})
        settle(0.8)
        lay = sh.snapshot()["windows"][0]
        c.expect(L.find(sh.snapshot(), hid) is not None and "history" not in (lay.get("drawers") or {}) and "history" not in M.drawers,
                 "dropped beside the timeline: docked there, its drawer gone, as Pin does")
        c.expect(M.pinned(sh, "history") == [hid], "and it counts as pinned")
        run("modern.unpin", tool="history")
        settle(0.8)
        run("window.markers")
        settle(0.8)
        lay = sh.snapshot()["windows"][0]
        mid = next(t["id"] for _, g in L.groups((lay.get("drawers") or {})["markers"]) for t in g["tabs"])
        before = sh.snapshot()
        sh.move("timeline", {"next_to": mid, "zone": "center"})
        settle(0.3)
        c.expect(L.find(sh.snapshot(), "timeline") == L.find(before, "timeline"), "a panel dropped on a drawer's tabs stays where it was")
        sh.move(mid, {"page": 0, "at": 1})
        settle(0.8)
        c.expect(L.find(sh.snapshot(), mid) is not None, "a drawer's tab dropped on the page tabs: a page of its own")
        run("modern.unpin", tool="markers")
        settle(0.8)
        lay = sh.snapshot()["windows"][0]
        c.expect("markers" in (lay.get("drawers") or {}) and len(lay["pages"]) == len(before["windows"][0]["pages"]), "Back into its drawer: the page it made is gone")

        print("== pinned on the second screen")
        far_side = "right" if not right_free else "left" if not left_free else None
        if far_side is None:
            print("  no second screen beside the window: skipped")
        else:
            MO.set_rail_side(A.Context(sh, None), far_side)
            settle(0.4)
            rail = M.rail
            rail.buttons["history"].trigger()
            hd = M.drawers.get("history")
            until(lambda: M.drawers.get("history") is not None and M.drawers["history"].far is not None and M.drawers["history"].out >= 1.0, 8)
            hd = M.drawers.get("history")
            far = hd.far.name() if hd is not None and hd.far is not None else None
            c.expect(far is not None, f"the History drawer out on the second screen ({far})")
            if far is not None:
                run("modern.pin", tool="history")
                settle(1.0)
                lay = sh.snapshot()
                wins = [w for w in lay["windows"][1:] if any(t["kind"] == "history" for pg in w["pages"] for _, g in L.groups(pg["root"]) for t in g["tabs"])]
                c.expect(len(wins) == 1 and wins[0]["screen"] == far and "history" not in (lay["windows"][0].get("drawers") or {}),
                         f"Pin: a window of its own on {far}, not docked in the main one ({[(w['screen'], w['geometry']) for w in wins]})")
                run("modern.unpin", tool="history")
                settle(1.0)
                lay = sh.snapshot()
                c.expect(len(lay["windows"]) == 1 and "history" in (lay["windows"][0].get("drawers") or {}),
                         f"Back into its drawer: the window gone ({len(lay['windows'])} windows)")
            MO.set_rail_side(A.Context(sh, None), "left" if left_free or not right_free else "right")
            settle(0.4)
            rail = M.rail

        print("== kept, and back again")
        snap = sh.snapshot()
        c.expect(set((snap["windows"][0].get("drawers") or {})) >= {"bins", "history", "mixer", "inspector"}, f"the drawers in the layout ({sorted(snap['windows'][0].get('drawers') or {})})")
        run("shell.use_face", name="classic")
        settle(0.8)
        c.expect(sh.face == "classic" and strip.isVisible() and M.rail is None and not M.drawers, "Classic: the tool strip back, the rail and drawers gone")
        g_rec = next(g for g in win.findChildren(Group) if g.currentWidget() is sh.widgets["record"])
        c.expect(g_rec.tabBar().isVisible() and g_rec.cornerWidget() is g_rec.corner and not getattr(sh.widgets["record"], "modern_name", None).isVisible(),
                 "the monitors' tabs and headers back, no name on the picture")
        c.expect("mixer" not in sh.widgets or not any(isinstance(w, MO.Drawer) for w in _ancestors(sh.widgets["mixer"])), "no panel left in a drawer")
        tl_menu = next(q.menu() for q in win.menuBar().actions() if q.text().replace("&", "") == "Timeline")
        tl_menu.clear()
        tl_menu.aboutToShow.emit()  # filled as it opens, by a hook that holds the menu
        c.expect(len(tl_menu.actions()) > 3, f"the Timeline menu fills as it opens, its menus the window's again ({len(tl_menu.actions())} entries)")
        run("shell.use_face", name="modern")
        settle(0.8)
        run("audio.mixer")
        until(lambda: M.drawers.get("mixer") is not None and M.drawers["mixer"].out >= 1.0)
        mx = M.drawers.get("mixer")
        c.expect(mx is not None and set(M.drawers) >= {"bins", "history", "mixer"} and mx.width_ == kept.get("mixer"),
                 f"Modern again: its drawers back, the Mixer at its width ({mx.width_ if mx else None})")
        print("== which screen is beside")
        two = {"A": (0, 0, 1920, 1080), "B": (1920, 0, 3840, 1080)}
        c.expect(MO.beside(two, "A", True) == "B" and MO.beside(two, "A", False) is None and MO.beside(two, "B", False) == "A",
                 "two side by side: each the other's neighbour on the side they share, none on the other")
        left = {"main": (0, 0, 2560, 1440), "left": (-1920, 200, 0, 1280)}  # to the left, lower, as Windows and macOS give it
        c.expect(MO.beside(left, "main", False) == "left" and MO.beside(left, "main", True) is None, "one to the left, offset down, is beside it")
        apart = {"A": (0, 0, 1920, 1080), "B": (0, 1080, 1920, 2160)}
        c.expect(MO.beside(apart, "A", True) is None and MO.beside(apart, "A", False) is None, "one above or below is beside neither side")

        print("== a second screen")
        side = "left" if not left_free else "right" if not right_free else None
        if side is None:
            print("  (one screen here, or none beside the main window's: not tried)")
        else:
            MO.set_rail_side(A.Context(sh, None), side)
            settle(0.4)
            want = M.far_screen(sh)
            c.expect(want is not None and M.rail.isVisible(), f"the rail on the {side}, beside {want.name() if want else None}")
            from editbrain_shell import hyprland as H
            hypr = H.here()
            if hypr:  # Hyprland places it: its place and the screens' are Hyprland's
                mon = next(m for m in H._json("monitors") if m["name"] == want.name())
                sc = mon["scale"] or 1
                g = QtCore.QRect(mon["x"], mon["y"], round(mon["width"] / sc), round(mon["height"] / sc))
            else:
                g = want.geometry() if want else None
            meet = (g.x() + g.width()) if M.far_side == "left" else g.x()
            far_edges = []

            def watch_far():
                dd = M.drawers.get("bins")
                if dd is None or dd.far is None or not dd.isVisible() or dd.out <= 0.05:
                    return
                if hypr:
                    cl = next((c for c in (H._json("clients") or []) if c.get("address") == dd.hypr), None)
                    if cl is None:
                        return
                    x0, w0 = cl["at"][0], cl["size"][0]
                else:
                    r = dd.win().geometry()
                    x0, w0 = r.x(), r.width()
                far_edges.append(x0 + w0 if dd.grows_left else x0)
            tf = QtCore.QTimer(interval=5)
            tf.timeout.connect(watch_far)
            tf.start()
            M.rail.buttons["bins"].trigger()
            until(lambda: M.drawers["bins"].out >= 1.0, secs=6)
            settle(0.3)
            bd = M.drawers["bins"]
            watch_far()  # once more, fully out (the slide can end before a look: each asks Hyprland)
            c.expect(bd.far is want and bd.holder is not None and bd.holder.isWindow() and bd.is_out() and (not hypr or bd.hypr is not None), f"Bins comes out onto {want.name()}, a window of its own there")
            # A window manager may hold a window a pixel or two off where it was asked to be (borders).
            c.expect(len(far_edges) >= 1 and max(abs(x - meet) for x in far_edges) <= 2,
                     f"joined at the screens' meeting edge each time it is looked at ({len(far_edges)} steps, at {sorted(set(far_edges))[:4]}, edge {meet}"
                     + ("" if far_edges else f"; drawer's address {bd.hypr}, ours {[(c.get('title'), c.get('at')) for c in H.ours().values()] if hypr else '-'}, "
                        f"holder {bd.holder is not None and bd.holder.isVisible()}, X: {_xstate(bd.holder or bd)}") + ")")
            e.set_preference(MO.FAR_SIZE, "whole")
            bd.read_far()
            bd.place()
            settle(0.6)
            got = bd.current_width() + MO.EDGE
            c.expect(abs(got - want.geometry().width()) <= 2, f"The whole screen: as wide as {want.name()} ({got} of {want.geometry().width()})")
            e.set_preference(MO.FAR_SIZE, remove=True)
            M.rail.buttons["bins"].trigger()
            until(lambda: not bd.isVisible())
            tf.stop()
            c.expect(not bd.isVisible(), "and back in")
        run("shell.use_face", name="classic")
        settle(0.5)
    finally:
        if sh is not None:
            sh.close()
        for k in list(e.preferences("shell.")):
            if k not in saved:
                e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        for k in list(e.preferences("modern.")):
            if k not in saved_sizes:
                e.set_preference(k, remove=True)
    sys.exit(1 if c.failures else 0)


def _move(w, pos):
    from PySide6 import QtCore, QtGui
    return QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, pos, QtCore.QPointF(w.mapToGlobal(pos.toPoint())),
                             QtCore.Qt.MouseButton.NoButton, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)


def _screen_pixel(win, at):
    """The colour the screen shows at `at` in window `win`, or None if it can't be read
    (under Hyprland, while the window is on a workspace no screen shows)."""
    from PySide6 import QtGui
    from editbrain_shell import hyprland as H
    if not H.here():
        g = win.mapToGlobal(at)
        screen = QtGui.QGuiApplication.screenAt(g)
        if screen is None:
            return None
        rel = g - screen.geometry().topLeft()
        img = logical(screen.grabWindow(0, rel.x(), rel.y(), 1, 1).toImage())
        return img.pixelColor(0, 0) if not img.isNull() else None
    import json
    import subprocess
    import tempfile
    shown = {m["activeWorkspace"]["id"]: m for m in (H._json("monitors") or [])}
    cl = next((c for c in H.ours().values() if c.get("title") == win.windowTitle()), None)
    if cl is None or cl["workspace"]["id"] not in shown:
        return None
    m = shown[cl["workspace"]["id"]]
    sc = m.get("scale") or 1
    x = cl["at"][0] + (at.x() / sc)
    y = cl["at"][1] + (at.y() / sc)
    path = os.path.join(tempfile.gettempdir(), f"modern-check-{os.getpid()}.png")
    if subprocess.run(["grim", "-g", f"{int(x)},{int(y)} 1x1", path], capture_output=True).returncode != 0:
        return None
    img = QtGui.QImage(path)
    os.remove(path)
    return img.pixelColor(0, 0) if not img.isNull() else None


def _xstate(w):
    import subprocess
    try:
        return subprocess.run(["xprop", "-id", hex(int(w.winId())), "WM_STATE", "WM_NAME", "_NET_WM_STATE"], capture_output=True, text=True,
                              timeout=2).stdout.replace("\n", " | ")[:300]
    except (OSError, subprocess.TimeoutExpired):
        return "?"


def _ancestors(w):
    p = w.parentWidget()
    while p is not None:
        yield p
        p = p.parentWidget()


if __name__ == "__main__":
    main()
