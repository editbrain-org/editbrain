"""Right-click menus throughout (menus.py's rules).

    .venv/bin/python python/context_menus_check.py --dir /tmp/context_menus

- A clip in the timeline: chosen by the right-click, a heading naming it, Match frame,
  Lift and Extract with their keys, Join grayed with the reason, Transition, Color,
  Sound and Markers submenus, and Help on the Timeline panel last.
- Every entry naming a command shows its key from the keymap, in every menu opened here.
- F1 on a lit entry opens that command's help; on an entry that is not a command, the
  menu's help page.
- It acts on what was clicked: a right-click on the timeline with the bin focused
  focuses the timeline.
- Lift and Extract with clips chosen in the focused timeline and no range marked take
  those clips out (a hole, then closed up); undone, they are back. With a range marked,
  Z lifts the range, not the clips chosen.
- The time ruler: Mark in here and Mark out here mark the frame clicked.
- Empty track space, a track header, a transition's band, both monitors' pictures, the
  Bins tree (and a slow second click renaming a bin), a bin's rows and empty space, a
  mixer strip (Reset the level puts it to 0 dB), the Projects window, the Output queue,
  and a panel's tab each have their menu, with Help last.
- A bin's column heading acts on the column clicked (its sort, hiding it) before the
  list of columns; a bin's empty space, a mixer strip, the Mixer's and the Output
  panel's own menus end with This panel; a strip has what it feeds and its automation.
- Every place a menu is made for is in menus.PLACES, and no file makes a raw QMenu but
  for a button's drop-down.
- A script's registry.menu_entry shows in its place's menu, before Help, and only when
  its `when` says so.
- Each menu is built within 50 ms.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import key_label  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

F = 705_600_000 * 1001 // 24000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain import registry
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import menus as M
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    # Qt's complaints while the menus open: a popup held by a monitor's picture (a native
    # child) said "must be a top level window" each time.
    complaints = []
    QtCore.qInstallMessageHandler(lambda mode, ctx, msg: complaints.append(msg) if "top level" in msg else None)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    shown, took = [], {}
    real = QtWidgets.QMenu

    class Seen(real):
        def exec(self, *_):
            shown.append(self)

    def opened(name, fn):
        """Open a menu by `fn`, kept rather than shown: its QMenu."""
        n = len(shown)
        t0 = time.perf_counter()
        fn()
        took[name] = (time.perf_counter() - t0) * 1000
        c.expect(len(shown) > n, f"{name}: a menu")
        return shown[-1] if len(shown) > n else real()

    def entries(m):
        out = []
        for q in m.actions():
            if q.menu() is not None:
                out.append(q)
                out += entries(q.menu())
            elif not q.isSeparator():
                out.append(q)
        return out

    def texts(m):
        return [q.text() for q in entries(m)]

    def find(m, start):
        return next((q for q in entries(m) if q.text().startswith(start)), None)

    def ends_with_help(name, m, title):
        last = [q for q in m.actions() if not q.isSeparator()][-1]
        c.expect(last.text().split("\t")[0] == title, f"{name}: {title!r} last ({last.text()!r})")

    def ctx_event(w, p):
        return QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, p, w.mapToGlobal(p))

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        # Help seen before (put back at the end): the first Help shown is Getting started
        # whatever asked, and a machine's own settings may not have seen it yet.
        e.set_preference("shell.help", {"seen": True})
        seq, clip = cut(e, a.dir)
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(500)
        sh = Shell(e)
        settle(1.2)
        QtWidgets.QMenu = Seen
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas
        TLW = lambda: sys.modules[type(tl).__module__].HEADER_W  # noqa: E731  (where the lanes begin)
        tracks = {t["name"]: t for t in tl.tracks}
        v1 = tracks["V1"]
        lane = {t["id"]: (top, lh) for t, top, lh in cv.lanes()}

        def at_frame(track, frame):
            top, lh = lane[track["id"]]
            return QtCore.QPoint(int(cv.x_of(frame * F)), int(top + lh / 2))

        print("== a clip in the timeline")
        sh.focus("bins")
        settle(0.1)
        m = opened("clip", lambda: cv.contextMenuEvent(ctx_event(cv, at_frame(v1, 700))))
        c.expect(sh.focused == "timeline", f"the right-click focuses the timeline ({sh.focused})")
        c.expect(len(tl.selected) == 2, f"and chooses the clip with its sound ({len(tl.selected)} chosen)")
        heads = [q.text() for q in m.actions() if q.isSeparator() and q.text()]
        c.expect(heads and heads[0].startswith("Clip · cam"), f"a heading naming it ({heads[:1]})")
        for want in map(key_label, ("Match frame\tShift+F", "Lift the chosen\tZ", "Extract the chosen\tX", "Add edit at the playhead\tH", "Turn off\tShift+D")):
            c.expect(want in texts(m), f"has {want!r}")
        join = find(m, "Join the through edit")
        c.expect(join is not None and not join.isEnabled() and "no through edit" in join.toolTip(),
                 f"Join grayed, the reason on hover ({join and join.toolTip()!r})")
        subs = [q.text() for q in m.actions() if q.menu() is not None]
        c.expect(all(s in subs for s in ("Transition", "Color", "Sound", "Markers")), f"submenus by subject ({subs})")
        ends_with_help("clip", m, "Help on the Timeline panel")

        print("== keys and F1")
        all_menus = [m]
        lift = find(m, "Lift the chosen")
        m.setActiveAction(lift)
        sh.keys.menu_help(m)
        settle(0.3)
        hp = sh.widgets.get("help")
        c.expect(hp is not None and hp.instance.page == "action/editbrain.lift", f"F1 on Lift opens its help ({hp and hp.instance.page})")
        sw = find(m, "V1: track color")
        sm = sw.menu()
        sm.setActiveAction(sm.actions()[0])
        sh.keys.menu_help(sm)
        settle(0.3)
        c.expect(hp.instance.page == "panel/timeline", f"F1 on a swatch: the menu's own help ({hp.instance.page})")

        print("== lift and extract the chosen")
        sh.focus("timeline")
        before = [(it["start"], it["dur"]) for it in e.timeline(seq)["tracks"][0]["items"]]
        tl.select([it for t in tl.tracks for it in t["items"] if it["start"] == before[0][0]][:2])
        steps = e.project()["undo"]
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.lift")
        settle(0.3)
        after = e.timeline(seq)["tracks"][0]["items"]
        c.expect(not after and e.timeline(seq)["tracks"][1]["items"] == [], f"Z with the clip chosen lifts it ({len(after)} left on V1)")
        e.undo()
        settle(0.3)
        c.expect(e.project()["undo"] == steps, "one undo step")
        e.add_edit([v1["id"], tracks["A1"]["id"]], 1000 * F)
        settle(0.3)
        first = next(it for it in tl.tracks[0]["items"] if it["start"] == 0)
        tl.select(tl.with_linked(tl.tracks[0], first))
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.extract")
        settle(0.3)
        rest = e.timeline(seq)["tracks"][0]["items"]
        c.expect(len(rest) == 1 and rest[0]["start"] == 0, f"X with the first half chosen extracts it, the rest closing up ({[(i['start'] // F, i['dur'] // F) for i in rest]})")
        e.undo()
        settle(0.3)
        first = next(it for it in tl.tracks[0]["items"] if it["start"] == 0)
        tl.select(tl.with_linked(tl.tracks[0], first))
        e.set_marks(seq, mark_in=1500 * F, mark_out=1600 * F)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.lift")
        settle(0.3)
        spans = [(i["start"] // F, (i["start"] + i["dur"]) // F) for i in e.timeline(seq)["tracks"][0]["items"]]
        c.expect(spans == [(0, 1000), (1000, 1500), (1600, 2400)], f"with a range marked, Z lifts the range, not the clips chosen ({spans})")
        e.undo()
        e.undo()
        settle(0.3)

        print("== the ruler, lanes, headers, transitions")
        tl.set_zoom(F / 4, around=0, at_x=TLW())  # 4 px a frame: a click lands in the frame meant
        settle(0.1)
        m = opened("ruler", lambda: cv.contextMenuEvent(ctx_event(cv, QtCore.QPoint(int(cv.x_of(240 * F)) + 1, 4))))
        all_menus.append(m)
        find(m, "Mark in here").trigger()
        settle(0.2)
        m = opened("ruler", lambda: cv.contextMenuEvent(ctx_event(cv, QtCore.QPoint(int(cv.x_of(480 * F)) + 1, 4))))
        find(m, "Mark out here").trigger()
        settle(0.2)
        tl.zoom_fit()
        settle(0.1)
        i, o = e.marks(seq)
        c.expect(i == 240 * F and o == 481 * F, f"Mark in here and Mark out here mark the frames clicked ({i and i // F}, {o and o // F})")
        e.set_marks(seq, clear_in=True, clear_out=True)
        ends_with_help("ruler", m, "Help on the Timeline panel")
        m = opened("lane", lambda: cv.contextMenuEvent(ctx_event(cv, at_frame(v1, 3000))))
        all_menus.append(m)
        c.expect(key_label("Choose everything to the right\tCtrl+Shift+→") in texts(m) and key_label("New picture track\tCtrl+Y") in texts(m), f"empty track space ({texts(m)[:4]})")
        hx = QtCore.QPoint(20, at_frame(v1, 0).y())
        m = opened("header", lambda: cv.contextMenuEvent(ctx_event(cv, hx)))
        all_menus.append(m)
        size = find(m, "Height")
        size = [q.text() for q in size.menu().actions()] if size is not None and size.menu() else []
        c.expect(key_label("Make every track taller\tCtrl+↑") in size and any(t.startswith("This track taller") for t in size), f"a track header's Height: this track, and every track with its key ({size})")
        ends_with_help("header", m, "Help on the Timeline panel")
        e.add_edit([v1["id"]], 1000 * F)
        e.set_transition([v1["id"]], 1000 * F, frames=24)
        settle(0.4)
        c.expect(bool(tl.transitions.get(v1["id"])), "a transition to right-click")
        if tl.transitions.get(v1["id"]):
            r = tl.transitions[v1["id"]][0]
            top, lh = lane[v1["id"]]
            band = cv.band(r, top, lh)
            m = opened("transition", lambda: cv.contextMenuEvent(ctx_event(cv, band.center().toPoint())))
            all_menus.append(m)
            c.expect(any(t.startswith("Change it…") for t in texts(m)) and any(t.startswith("Remove the transition") for t in texts(m)),
                     f"a transition's band: Change it…, Remove ({texts(m)})")
        e.undo()
        e.undo()
        settle(0.3)

        print("== the monitors")
        for role, want in (("record", key_label("Match frame\tShift+F")), ("source", key_label("Splice-in (insert)\tV"))):
            mon = sh.widgets[role].instance
            pic = mon.body.picture
            ev = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, QtCore.QPoint(10, 10), pic.mapToGlobal(QtCore.QPoint(10, 10)))
            m = opened(role, lambda: mon.mouse.eventFilter(pic, ev))
            all_menus.append(m)
            c.expect(want in texts(m) and f"Mark in\t{sh.key_text('editbrain.mark_in')}" in texts(m) and any(q.menu() and q.text() == "Guides" for q in m.actions()),
                     f"the {role} picture: {want!r}, Mark in, Guides ({texts(m)[:6]})")
            ends_with_help(role, m, "Help on the Monitor panel")
        # Shown for real once (the menus here are kept, not shown): Qt says nothing.
        m.popup(pic.mapToGlobal(QtCore.QPoint(10, 10)))
        settle(0.3)
        m.close()
        settle(0.1)
        c.expect(not complaints, f"a monitor's picture menu shown: Qt says nothing about it ({complaints[:1]})")

        print("== bins")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Day 2 rushes", "editbrain.contents": [clip]}, label="bin")
        settle(0.6)
        bins = sh.widgets["bins"].instance
        tree = bins.tree
        it = next(i for i in tree.findItems("Day 2 rushes", QtCore.Qt.MatchFlag.MatchRecursive))
        tree.clearSelection()
        p = tree.visualItemRect(it).center()
        m = opened("bins tree", lambda: tree.contextMenuEvent(ctx_event(tree.viewport(), p)))
        all_menus.append(m)
        for want in map(key_label, ("Open\tEnter", "Rename\tF2", "New bin\tCtrl+N", "Delete (into the Trash)\tDelete")):
            c.expect(want in texts(m), f"a bin in the tree: {want!r}")
        ends_with_help("bins tree", m, "Help on the Bins panel")
        QtWidgets.QMenu = real
        tree.setFocus()
        from PySide6 import QtTest
        QtTest.QTest.mouseClick(tree.viewport(), QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, p)
        settle(QtWidgets.QApplication.doubleClickInterval() / 1000 + 0.3)
        c.expect(tree.state() == QtWidgets.QAbstractItemView.State.EditingState, "a slow second click on the chosen bin renames it")
        QtTest.QTest.keyClick(tree.viewport().focusWidget() or tree, QtCore.Qt.Key.Key_Escape)
        settle(0.2)
        QtWidgets.QMenu = Seen
        pane = bins.open_bin(b)
        settle(0.8)
        rid = pane.model.rows[0]["id"]
        m = opened("bin row", lambda: pane.clip_menu(QtCore.QPoint(0, 0), rid))
        all_menus.append(m)
        for want in map(key_label, ("Load in its monitor\tEnter", "Rename\tF2", "Subclip from the marks\tAlt+S")):
            c.expect(want in texts(m), f"a clip in a bin: {want!r}")
        c.expect(any(q.menu() and q.text() == "Stack" for q in m.actions()), "and its Stack submenu")
        ends_with_help("bin row", m, "Help on the Bin panel")
        m = opened("bin empty", lambda: pane.empty_menu(QtCore.QPoint(0, 0)))
        all_menus.append(m)
        c.expect(any(t.startswith("Show as frames") for t in texts(m)), "empty space in a bin: Show as frames")
        subs = lambda m: [q.text() for q in m.actions() if q.menu()]  # noqa: E731
        c.expect("This panel" in subs(m), f"and This panel (Close, Move to…) at its end ({subs(m)})")
        # A column's heading: the column clicked first (its sort, hiding it), then every column.
        hdr = pane.table.horizontalHeader()
        col = pane.model.columns[1]
        m = opened("bin column", lambda: pane.header_menu(QtCore.QPoint(hdr.sectionViewportPosition(1) + 4, 4)))
        all_menus.append(m)
        c.expect(texts(m)[:3] == ["Sort by this column", "Sort by it, last first", "Hide this column"], f"a column's heading: its own first ({texts(m)[:3]})")
        find(m, "Sort by it, last first").trigger()
        settle(0.5)
        c.expect(pane.view.get("bin.sort") == [col.key, True], f"Sort by it, last first: the bin sorted by {col.title} ({pane.view.get('bin.sort')})")
        m = opened("bin column", lambda: pane.header_menu(QtCore.QPoint(hdr.sectionViewportPosition(1) + 4, 4)))
        find(m, "Unsorted").trigger()
        settle(0.5)
        c.expect(not pane.view.get("bin.sort"), "Unsorted puts it back")
        ends_with_help("bin column", m, "Help on the Bin panel")

        print("== mixer, projects, output, tabs")
        e.set_monitor("record")  # the mixer follows the active monitor: the record sequence's tracks
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.8)
        mx = sh.widgets["mixer"].instance
        a1 = tracks["A1"]["id"]
        e.set_property(a1, "editbrain.gain", 2.0)
        settle(0.6)
        strip = mx.strips[a1]
        m = opened("strip", lambda: strip.contextMenuEvent(ctx_event(strip, QtCore.QPoint(5, 5))))
        all_menus.append(m)
        find(m, "Reset the level").trigger()
        settle(0.4)
        g = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a1).get("props", {}).get("editbrain.gain", 1.0)
        c.expect(abs(g - 1.0) < 1e-6, f"a mixer strip's Reset the level: 0 dB ({g})")
        ends_with_help("strip", m, "Help on the Audio Mixer panel")
        # The strip's own two buttons are on its right-click too, and the Mixer's own after.
        c.expect({"Feeds", "Automation", "All tracks", "This panel"} <= set(subs(m)), f"a strip: what it feeds, its automation, every track's, This panel ({subs(m)})")
        feeds = next(q.menu() for q in m.actions() if q.menu() and q.text() == "Feeds")
        c.expect([q.text().split("\t")[0] for q in feeds.actions() if not q.isSeparator()][:1] == ["Master"] and feeds.actions()[0].isChecked(), "Feeds: the Master, ticked")
        m = opened("mixer", lambda: mx.more_menu(QtCore.QPoint(5, 5)))
        all_menus.append(m)
        c.expect(any(t.startswith("The Mixer sets the tracks") for t in texts(m)) and "This panel" in subs(m), f"the Mixer's ⋯: its own ({texts(m)[:4]})")
        ends_with_help("mixer", m, "Help on the Audio Mixer panel")
        A.run(A.Context(sh, sh.focused_panel()), "project.window")
        settle(0.8)
        pw = sh.projects_window
        m = opened("projects", lambda: pw.more_menu(QtCore.QPoint(5, 5)))
        all_menus.append(m)
        c.expect(any(t.startswith("New project") for t in texts(m)), f"the Projects and libraries window's ⋯ ({texts(m)[:4]})")
        pw.close()
        A.run(A.Context(sh, sh.focused_panel()), "output.window")
        settle(0.8)
        out = sh.widgets["output"].instance
        m = opened("output", lambda: out.job_menu(QtCore.QPoint(5, 5)))
        all_menus.append(m)
        c.expect(any(t.startswith("Clear the finished") for t in texts(m)), "the Output queue")
        m = opened("output panel", lambda: out.more_menu(QtCore.QPoint(5, 5)))
        all_menus.append(m)
        c.expect(any(t.startswith("Render with the chosen preset") for t in texts(m)) and "This panel" in subs(m), f"the Output panel's ⋯: render, the queue's own ({texts(m)[:3]})")
        m = opened("tab", lambda: sh.panel_menu("timeline", QtCore.QPoint(0, 0)))
        all_menus.append(m)
        c.expect(any(q.menu() and q.text() == "Text size" for q in m.actions()), "a panel's tab: Text size")
        ends_with_help("tab", m, "Help on the Timeline panel")

        print("== every key shown")
        bad = []
        for mm in all_menus:
            for q in entries(mm):
                name = M.action_of(q)
                key = sh.key_text(name) if name else ""
                if key and not q.text().endswith("\t" + key):
                    bad.append(q.text())
        c.expect(not bad, f"every command shows its key as the keymap has it ({bad[:5]})")

        print("== a script's entry")
        registry.menu_entry("timeline.clip", "editbrain.clear_marks", "Clear the marks (a script's)", when=lambda thing: len(thing["items"]) > 0)
        try:
            m = opened("clip", lambda: cv.contextMenuEvent(ctx_event(cv, at_frame(v1, 700))))
            acts = [q for q in m.actions() if not q.isSeparator()]
            c.expect(acts[-2].text().startswith("Clear the marks (a script's)\tG"), f"a script's entry, before Help ({acts[-2].text()!r})")
            registry.menu_entries["timeline.clip editbrain.clear_marks"].when = lambda thing: False
            m = opened("clip", lambda: cv.contextMenuEvent(ctx_event(cv, at_frame(v1, 700))))
            c.expect(not any(t.startswith("Clear the marks (a script's)") for t in texts(m)), "left out when its `when` says no")
        finally:
            registry.menu_entries.pop("timeline.clip editbrain.clear_marks", None)

        print("== in the source")
        import re
        shell_dir = os.path.join(HERE, "editbrain_shell")
        # (The other interfaces in shells/ name their own places for their own menus.)
        files = [os.path.join(d, f) for d, _, fs in os.walk(shell_dir) for f in fs if f.endswith(".py") and os.sep + "shells" + os.sep not in os.path.join(d, f)]
        used, raw = {}, []
        for f in files:
            text = open(f, encoding="utf-8").read()
            name = os.path.relpath(f, shell_dir)
            for place in re.findall(r'Menu\([A-Za-z_.]+, *"([a-z_.]+)"', text):
                used.setdefault(place, name)
            if "QtWidgets.QMenu(" in text and name != "menus.py":
                raw.append(name)
        missing = {p: f for p, f in used.items() if p not in M.PLACES}
        c.expect(not missing, f"every place a menu is made for is in menus.PLACES ({missing})")
        # Not right-click menus: a button's own drop-down list (filled through menus.Menu
        # where it holds commands), and a dialog's pick list. A new file here needs a reason.
        allowed = {"overflow.py", "colour_lists.py", os.path.join("kinds", "keyboard.py"), os.path.join("kinds", "titler.py")}
        c.expect(set(raw) <= allowed, f"no raw QMenu but a button's drop-down ({sorted(set(raw) - allowed)})")

        slow = {k: round(v) for k, v in took.items() if v > 50}
        c.expect(not slow, f"each menu built within 50 ms (slowest {max(took.values()):.0f} ms; over: {slow})")
    finally:
        QtWidgets.QMenu = real
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Context menus check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
