"""Panel headers and menus (docs/design-guide.md), in the shell.

    .venv/bin/python python/panel_header_check.py --dir /tmp/panel_header

- Every group with tabs has the header strip: its tab bar header_h (30) tall, the ⋯ at
  its right.
- ⋯ shows the showing panel's own menu where it has one (the Assistant's: New
  conversation, Set API key), else its tab's (Maximize, Close).
- A panel's header() is shown right of its tabs while it is the one showing, hidden when
  another tab is, and back when it is again.
- Menus that were raw are standard now: the Scopes cell's (its kinds ticked, How many 1
  to 4), a bin's column headings' (New field… a command, Help last) and the Projects
  window's Folders (Help last).
- Settings lists Render cache and System analytics among its areas.
- Keys: in the Bins panel Ctrl+Shift+B is New folder and Ctrl+Shift+N New sequence, as in
  a bin.
- Window ▸ Panels lists Generate and Settings.
- The menu bar's When cutting in choices are ticked, the one set.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain import registry
    from editbrain_shell import actions as A
    from editbrain_shell import settings as ST
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Group, Shell

    c = Check()
    e = Engine(a.socket)
    saved = {k: e.preferences(k).get(k) for k in (A.UNPATCHED,)}
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    shown = []
    real = QtWidgets.QMenu

    class Seen(real):
        def exec(self, *_):
            shown.append(self)

    def texts(m):
        out = []
        for q in m.actions():
            if q.isSeparator():
                continue
            out.append(q.text().split("\t")[0])
            if q.menu() is not None:
                out += [x.text().split("\t")[0] for x in q.menu().actions() if not x.isSeparator()]
        return out

    # A panel kind with a header of its own, for the check.
    @registry.panel("header_test", "Header test")
    class HeaderTest(registry.Panel):
        def build(self):
            return QtWidgets.QLabel("body")

        def header(self):
            w = QtWidgets.QLabel("HEADER-OF-TEST")
            w.setObjectName("header_test_header")
            return w

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        seq, _clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)

        print("== the header strip")
        groups = [g for g in sh.windows[0].findChildren(Group) if g.tabBar().isVisible()]
        c.expect(groups and all(g.corner.isVisible() and g.more.isVisible() and g.tabBar().height() >= 30 for g in groups),
                 f"every group with tabs: the header strip, 30 tall, its ⋯ ({[(g.tabBar().height(), g.more.isVisible()) for g in groups]})")
        tl = next(g for g in groups if any(g.widget(i).panel["kind"] == "timeline" for i in range(g.count())))
        QtWidgets.QMenu = Seen
        tl.setCurrentIndex(next(i for i in range(tl.count()) if tl.widget(i).panel["kind"] == "timeline"))
        tl.more_menu()
        QtWidgets.QMenu = real
        got = texts(shown[-1]) if shown else []
        c.expect(any(t.startswith("Maximize") for t in got) and "Close" in got, f"⋯ on the Timeline: its tab's menu ({got[:3]})")

        print("== a panel's own")
        A.run(A.Context(sh, sh.focused_panel()), "window.assistant") if "window.assistant" in A.ACTIONS else None
        settle(0.8)
        ah = sh.widgets.get("assistant")
        g = ah.parent().parent() if ah is not None else None
        while g is not None and not isinstance(g, Group):
            g = g.parent()
        if g is not None:
            g.setCurrentWidget(ah)
            QtWidgets.QMenu = Seen
            n = len(shown)
            g.more_menu()
            QtWidgets.QMenu = real
            got = texts(shown[-1]) if len(shown) > n else []
            c.expect("New conversation" in got and "Set API key…" in got, f"⋯ on the Assistant: its own menu ({got[:4]})")
        else:
            c.expect(False, "the Assistant opened")

        print("== a header")
        sh.open_panel({"id": "header_test", "kind": "header_test", "title": "Header test"}, next_to="timeline")
        settle(0.6)
        hh = sh.widgets.get("header_test")
        g = hh.parent()
        while g is not None and not isinstance(g, Group):
            g = g.parent()
        g.setCurrentWidget(hh)
        settle(0.2)
        hw = g.corner.findChild(QtWidgets.QLabel, "header_test_header")
        c.expect(hw is not None and hw.isVisible(), "its header right of its tabs while it shows")
        other = next(i for i in range(g.count()) if g.widget(i) is not hh)
        g.setCurrentIndex(other)
        settle(0.2)
        c.expect(hw is not None and not hw.isVisible(), "hidden when another tab shows")
        g.setCurrentWidget(hh)
        settle(0.2)
        c.expect(hw is not None and hw.isVisible(), "and back with it")

        print("== a layout applied again (as opening a project does)")
        import shiboken6
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.6)
        mg = sh.group_of("mixer")
        mg.setCurrentWidget(sh.widgets["mixer"])  # showing: its header in the corner
        settle(0.2)
        mx = sh.widgets.get("mixer")
        seg = getattr(getattr(mx, "instance", None), "mode_seg", None)
        tl_hdr = sh.widgets["timeline"].header()
        sh.apply(sh.snapshot())
        settle(0.6)
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete.value)
        c.expect(seg is not None and shiboken6.isValid(seg) and tl_hdr is not None and shiboken6.isValid(tl_hdr),
                 "the panels' headers kept, not deleted with the old groups")
        try:
            mx.instance.refresh()
            ok = True
        except RuntimeError as ex:
            ok = str(ex)
        c.expect(ok is True, f"the Mixer refreshes after it ({ok})")
        old = mx.instance
        mx.build(old.state())  # made again, as opening a project does, a refresh of the old one still to come
        settle(0.4)
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete.value)  # deleted, as the running shell's loop does
        try:
            old.refresh()
            ok = True
        except RuntimeError as ex:
            ok = str(ex)
        c.expect(ok is True and mx.instance is not old, f"the Mixer made again: the old one's late refresh does nothing ({ok})")
        tg = sh.group_of("timeline")
        tg.setCurrentWidget(sh.widgets["timeline"])
        settle(0.2)
        c.expect(tl_hdr.isVisible() and tl_hdr.parent() is tg.corner, "the Timeline's header in its new group's corner, showing")

        print("== menus made standard")
        A.reveal(sh, *next((p[1], p[2], p[3], p[4], p[5]) for p in A.PANELS if p[0] == "window.scopes"))
        settle(0.8)
        sc = sh.widgets.get("scopes")
        if sc is not None and sc.instance is not None:
            QtWidgets.QMenu = Seen
            n = len(shown)
            sc.instance.menu(sc.instance.cells[0], QtCore.QPoint(0, 0))
            QtWidgets.QMenu = real
            got = texts(shown[-1]) if len(shown) > n else []
            c.expect("How many" in got and "3 scopes" in got and got[-1].startswith("Help on"), f"Scopes: kinds, How many 1 to 4, Help last ({got})")
        bin_host = next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)
        if bin_host is not None and bin_host.instance is not None and hasattr(bin_host.instance, "header_menu"):
            QtWidgets.QMenu = Seen
            n = len(shown)
            try:
                bin_host.instance.header_menu(QtCore.QPoint(0, 0))
            finally:
                QtWidgets.QMenu = real
            got = texts(shown[-1]) if len(shown) > n else []
            c.expect("New field…" in got and got[-1].startswith("Help on"), f"a bin's columns: New field…, Help last ({got[-3:]})")
        else:
            print("  (no bin open: its column menu not checked)")
        A.run(A.Context(sh, sh.focused_panel()), "project.window")
        settle(0.8)
        pw = sh.projects_window
        n = len(shown)
        QtWidgets.QMenu = Seen
        try:
            pw.folders_menu()
        finally:
            QtWidgets.QMenu = real
        got = texts(shown[-1]) if len(shown) > n else []
        c.expect(got and got[0] == "Add a project folder…" and got[-1].startswith("Help on"), f"Folders: standard, Help last ({got})")
        pw.close()

        print("== settings, keys, Window ▸ Panels, ticks")
        c.expect("Render cache" in ST.AREAS and "System analytics" in ST.AREAS, "Settings lists Render cache and System analytics")
        bins_kind = registry.panels["bins"].cls
        c.expect(bins_kind.keys.get("ctrl+shift+b") == "bins.new_folder" and bins_kind.keys.get("ctrl+shift+n") == "editbrain.new_sequence",
                 "Bins: Ctrl+Shift+B New folder, Ctrl+Shift+N New sequence")
        win = next(q.menu() for q in sh.windows[0].menuBar().actions() if q.text() == "&Window")
        panels_menu = next(q.menu() for q in win.actions() if q.text() == "Other panels")
        names = [q.text().split("\t")[0] for q in panels_menu.actions()]
        c.expect("Generate" in names and "Settings" in names, "Window ▸ Other panels lists Generate and Settings")
        # A choice that is a setting is ticked when set: the Timeline menu's Trim shows.
        from editbrain_shell import trim_view as TV
        was = TV.shows(sh)
        TV.set_shows(sh, "this")
        tl_menu = next(q.menu() for q in sh.windows[0].menuBar().actions() if q.text() == "&Timeline")
        tl_menu.aboutToShow.emit()
        trim = next(q.menu() for q in tl_menu.actions() if q.menu() is not None and q.text() == "Trim")
        shows = {q.data(): q for q in trim.actions() if isinstance(q.data(), str) and q.data().startswith("trim.shows_")}
        this, both = shows.get("trim.shows_this"), shows.get("trim.shows_both")
        c.expect(this is not None and this.isCheckable() and this.isChecked() and both is not None and not both.isChecked(),
                 "Timeline ▸ Trim: the choice of what trim shows that is set is ticked, the others not")
        TV.set_shows(sh, was)
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        QtWidgets.QMenu = real
        for k, v in saved.items():
            e.set_preference(k, v) if v is not None else e.set_preference(k, remove=True)
        if sh is not None and sh.windows:
            sh.close()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Panel header check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
