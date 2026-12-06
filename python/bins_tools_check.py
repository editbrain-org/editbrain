"""Bins and tools apart: the bin area (the Bins panel's tree, the open bins as tabs of
their own beside it) and the tools shown over it from the tool strip.

    .venv/bin/python python/bins_tools_check.py --dir /tmp/binstools

In the default layout the tree shows no tab; opened, bins go into a group of their own
beside it, the second with the first, never among the tools. The tool strip down the
window's left has Bins and a button a tool: Mixer shows the Audio Mixer over the bins (the
monitors not moving), ticked; clicked again the bins come back. The Inspector's action
shows it there too, and Esc in it brings the bins back; opening a bin while a tool shows
brings the bins forward. The layout kept has the stack, and comes back the same. A layout
from before, a group mixing the tree, bins and tools, opens apart: the bins beside the
tree, the tools over them. With the bins closed, Bins brought back among the timeline's
tabs and a bin opened from there: it opens in a group beside them, every group still
there. Once each tool is made, each switch within 50 ms (the panel refreshing as it shows, as clicking its tab did).
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402

CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    import shiboken6
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Group, Stack
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    shells = []

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.005)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    try:
        _seq, clip = cut(e, a.dir)
        b1 = e.add_object("editbrain.bin", {"editbrain.name": "Scene 36", CONTENTS: [clip]})
        b2 = e.add_object("editbrain.bin", {"editbrain.name": "Scene 37", CONTENTS: [clip]})
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        shells.append(sh)
        settle(1.0)
        win = sh.windows[0]
        bins = sh.widgets["bins"].instance

        def kinds(g):
            return [g.widget(i).panel["kind"] for i in range(g.count())]

        print("== the bin area")
        tree = sh.group_of("bins")
        c.expect(kinds(tree) == ["bins"] and tree.tabBar().isVisible(), f"the tree alone, with its tab to move the bin area by ({kinds(tree)})")
        st = next(iter(sh.stacks()), None)
        c.expect(st is not None and st.currentIndex() == 0 and (st.widget(0) is tree or st.widget(0).isAncestorOf(tree)), "the bins showing, the tools behind")
        rec = sh.widgets["record"]
        rec_w = rec.width()
        bins.open_bin(b1)
        settle(0.3)
        g1 = sh.group_of(f"bin-{b1}")
        c.expect(g1 is not None and g1 is not tree and kinds(g1) == ["bin"] and g1.tabBar().isVisible(), f"a bin opens in a group of its own beside the tree ({kinds(g1) if g1 else None})")
        c.expect(g1.mapTo(win, QtCore.QPoint(0, 0)).x() > tree.mapTo(win, QtCore.QPoint(0, 0)).x() and tree.width() < g1.width(),
                 f"to its right, the tree narrower ({tree.width()} and {g1.width()})")
        bins.open_bin(b2)
        settle(0.3)
        c.expect(sh.group_of(f"bin-{b2}") is g1 and kinds(tree) == ["bins"], "the second with the first, the tree still alone")
        c.expect(rec.width() == rec_w, f"the monitors did not move ({rec.width()}, was {rec_w})")

        print("== the tool strip")
        strip = win.tool_strip
        names = [q.text() for q in strip.actions() if q.text()]
        c.expect(names[:2] == ["«", "Bins"] and {"Mixer", "Inspector", "Color", "Output", "Markers"} <= set(names) and "Projects" not in names,
                 f"down the window's left: the chevron to narrow it, Bins, then the tools ({names})")
        left = strip.mapTo(win, QtCore.QPoint(0, 0)).x()
        c.expect(strip.isVisible() and left <= tree.mapTo(win, QtCore.QPoint(0, 0)).x() and strip.buttons["bins"].isChecked(),
                 f"on the left, before the bins, Bins ticked (at x {left})")
        t0 = time.perf_counter()
        strip.buttons["mixer"].trigger()
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.3)
        mix = sh.widgets.get("mixer") or next((h for h in sh.widgets.values() if h.panel["kind"] == "mixer"), None)
        c.expect(mix is not None and mix.isVisible() and st.currentIndex() == 1 and not g1.isVisible(), "Mixer shows the Audio Mixer over the bins")
        print(f"  (shown in {ms:.0f} ms, the first time, made then)")
        c.expect(strip.buttons["mixer"].isChecked() and not strip.buttons["bins"].isChecked(), "Mixer ticked")
        c.expect(rec.width() == rec_w and kinds(sh.group_of(mix.panel["id"])) == ["mixer"],
                 f"the monitors did not move, the mixer among the tools ({kinds(sh.group_of(mix.panel['id']))})")
        # Design guide rule 3: a tool shown over the bins keeps its header, with
        # its own tab alone; the strip is the others'.
        g = sh.group_of(mix.panel["id"])
        shown = [g.tabText(i) for i in range(g.count()) if g.tabBar().isTabVisible(i)]
        c.expect(len(shown) == 1 and g.currentWidget() is mix, f"the tool shows its own tab alone: the strip is the others' ({shown})")
        t0 = time.perf_counter()
        strip.buttons["mixer"].trigger()
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.2)
        c.expect(st.currentIndex() == 0 and g1.isVisible() and strip.buttons["bins"].isChecked(), f"clicked again, the bins come back ({ms:.0f} ms)")

        def switch(q):
            t0 = time.perf_counter()
            q.trigger()
            app.processEvents()
            ms = (time.perf_counter() - t0) * 1e3
            settle(0.15)
            return ms

        # Each tool's panel is made the first time it shows (50 to 100 ms here, once).
        tools = ["history", "mixer", "inspector", "colour", "titler", "markers", "output"]
        for k in tools:
            switch(strip.buttons[k])
            switch(strip.buttons[k])
        took, shown = {}, {}
        for k in tools:
            a = switch(strip.buttons[k])
            shown[k] = strip.showing()
            took[k] = (round(a), round(switch(strip.buttons[k])))
        c.expect(shown == {k: k for k in tools} and all(st.currentIndex() == 0 for st in sh.stacks()), f"each tool's button shows it, and again the bins ({shown})")
        # As clicking its tab did: the panel's own refresh on showing.
        c.expect(all(max(v) < 50 for v in took.values()), f"once made, each shows and the bins come back within 50 ms (show, back: {took})")
        strip.buttons["mixer"].trigger()
        settle(0.2)
        t0 = time.perf_counter()
        strip.buttons["bins"].trigger()
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(st.currentIndex() == 0 and ms < 30, f"Bins brings them back too ({ms:.0f} ms)")

        print("== a tool's own command, and Esc")
        from editbrain_shell import actions as A
        A.run(A.Context(sh, sh.focused_panel()), "inspector.window")
        settle(0.4)
        ins = next(h for h in sh.widgets.values() if h.panel["kind"] == "inspector")
        c.expect(st.currentIndex() == 1 and ins.isVisible() and strip.buttons["inspector"].isChecked(), "Inspector's command shows it over the bins, ticked")
        sh.show_panel(ins.panel["id"])
        settle(0.2)
        f = app.focusWidget()
        c.expect(f is not None and st.widget(1).isAncestorOf(f), f"focused in it ({type(f).__name__ if f else None})")
        QtTest.QTest.keyClick(f, QtCore.Qt.Key.Key_Escape)
        settle(0.3)
        c.expect(st.currentIndex() == 0 and g1.isVisible(), "Esc in it brings the bins back")
        strip.buttons["history"].trigger()
        settle(0.3)
        bins.open_bin(b1)
        settle(0.3)
        c.expect(st.currentIndex() == 0 and g1.isVisible() and g1.currentWidget().panel["id"] == f"bin-{b1}", "opening a bin while a tool shows brings the bins forward")

        print("== another panel among the tools")
        sh.open_panel({"id": "help", "kind": "help", "title": "Help"}, next_to="bins")
        settle(0.4)
        q = strip.extra.get("help")
        c.expect(q is not None and q.text() == "Help" and q.isChecked() and st.currentIndex() == 1, "Help opened beside the bins goes over them, with a button of its own on the strip, ticked")
        if q is not None:
            q.trigger()
            settle(0.2)
            c.expect(st.currentIndex() == 0 and not q.isChecked(), "clicked, the bins come back")
        sh.close_in_place(["help"])
        settle(0.2)
        c.expect("help" not in strip.extra, "closed, its button goes")

        print("== a tool docked beside the bins")
        mid = mix.panel["id"]
        sh.move(mid, {"next_to": "record", "zone": "left"})
        settle(0.5)
        mix = sh.widgets[mid]
        st = next(iter(sh.stacks()), None)
        g1 = sh.group_of(f"bin-{b1}")
        c.expect(mix.isVisible() and g1 is not None and g1.isVisible() and not strip.among_tools(mix),
                 "dragged out, the mixer shows with the bins at once")
        c.expect(not strip.buttons["mixer"].isVisible(), "its button leaves the strip")
        sh.move(mid, {"next_to": "bins", "zone": "center"})  # what a drop on the strip does
        settle(0.5)
        mix = sh.widgets[mid]
        st = next(iter(sh.stacks()), None)
        c.expect(strip.among_tools(mix) and strip.buttons["mixer"].isVisible() and kinds(sh.group_of("bins")) == ["bins"],
                 f"dropped back, it is among the tools again, its button back, the tree still alone")
        sh.show_bins()
        settle(0.2)

        print("== the bin area moved whole")
        sh.move("bins", {"next_to": "timeline", "zone": "right"})
        settle(0.6)
        st = next(iter(sh.stacks()), None)
        tree = sh.group_of("bins")
        tl = sh.group_of("timeline")
        c.expect(st is not None and st.widget(0).isAncestorOf(tree) and st.widget(0).isAncestorOf(sh.group_of(f"bin-{b1}")) and st.tool_groups(),
                 "the Bins panel's tab dragged: the tree, the open bins and the tools go together")
        c.expect(tl is not None and st.mapTo(win, QtCore.QPoint(0, 0)).x() > tl.mapTo(win, QtCore.QPoint(0, 0)).x(), "to the timeline's right")
        sh.move("bins", {"edge": "left", "next_to": "timeline"})  # dropped along the window's left edge
        settle(0.6)
        st = next(iter(sh.stacks()), None)
        tl, src = sh.group_of("timeline"), sh.group_of("source")
        page = tl.page_widget() if tl is not None else None
        x = lambda w: w.mapTo(win, QtCore.QPoint(0, 0)).x()  # noqa: E731
        c.expect(st is not None and page is not None and st.height() >= page.height() - 2 and x(st) <= x(tl) and abs(x(tl) - x(src)) <= 2,
                 f"along the window's left edge: the bin area top to bottom, the timeline's left edge in line with the source monitor's ({x(tl) if tl else None}, {x(src) if src else None})")
        g = tl
        side = g.page_edge(QtCore.QPoint(5, g.height() // 2)) if g is not None else None
        mid = g.page_edge(QtCore.QPoint(g.width() // 2, g.height() // 2)) if g is not None else None
        c.expect(side is None and mid is None, f"the timeline is no longer at the edge, so a drop on it splits beside it ({side}, {mid})")
        e0 = sh.group_of("bins")
        c.expect(e0 is not None and e0.page_edge(QtCore.QPoint(5, e0.height() // 2)) == "left", "a drop near the window's edge, on the bins, goes beside the whole page")

        print("== the strip narrowed")
        wide = strip.width()
        A.run(A.Context(sh, sh.focused_panel()), "shell.tool_strip")
        settle(0.2)
        shown_buttons = [q.text() for q in strip.actions() if q.isVisible() and q.text()]
        c.expect(strip.label.isVisible() and strip.label.height() > strip.label.width(), f"TOOLS written down it ({strip.label.width()}x{strip.label.height()})")
        c.expect(not strip.chevron.icon().isNull() and strip.widgetForAction(strip.chevron).iconSize().height() >= 20,
                 f"its chevron an icon as big as the tools' ({strip.widgetForAction(strip.chevron).iconSize().height()} px)")
        chev = strip.widgetForAction(strip.chevron)
        c.expect(strip.isVisible() and strip.compact and shown_buttons == ["»"] and strip.width() <= chev.sizeHint().width() + 12
                 and sh.snapshot()["windows"][0].get("tool_strip") is False,
                 f"Tool strip closes it to its chevron alone, just wide enough, kept in the layout ({wide} to {strip.width()} px; {shown_buttons})")
        A.run(A.Context(sh, sh.focused_panel()), "inspector.window")
        settle(0.3)
        c.expect(st.currentIndex() == 1, "a tool's command still shows it over the bins")
        sh.show_bins()
        QtTest.QTest.mouseClick(strip.label, QtCore.Qt.MouseButton.LeftButton)
        settle(0.2)
        c.expect(strip.isVisible() and not strip.compact and strip.width() >= wide and "Mixer" in [q.text() for q in strip.actions() if q.isVisible()]
                 and "tool_strip" not in sh.snapshot()["windows"][0], "a click on TOOLS opens it again, every button back")

        print("== the layout kept")
        snap = sh.snapshot()
        stacks = [n for w in snap["windows"] for p in w["pages"] for n in nodes(p["root"]) if n.get("split") == "stack"]
        c.expect(len(stacks) == 1 and {t["kind"] for _, g in L.groups(stacks[0]["children"][1]) for t in g["tabs"]} >= {"history", "mixer", "inspector"},
                 "the stack is kept, the tools in it")
        sh.save(force=True)
        sh.quit()
        settle(0.5)
        sh = Shell(e)
        shells.append(sh)
        settle(1.0)
        again = sh.snapshot()
        c.expect(shape(again) == shape(snap), "and comes back the same")

        print("== a layout from before")
        sh.quit()
        settle(0.5)
        P = L.panel
        mixed = L.tabs(P("bins", "bins", "Bins"), P(f"bin-{b1}", "bin", "Scene 36", bin=b1), P("projects", "projects", "Projects"),
                       P("mixer", "mixer", "Audio Mixer"), P(f"bin-{b2}", "bin", "Scene 37", bin=b2), current=2)
        old = L.default()
        old["windows"][0]["pages"][0]["root"]["children"][0] = mixed  # as layouts were before the bin area: one group
        e.set_preference(LAYOUT, old)
        sh = Shell(e)
        shells.append(sh)
        settle(1.0)
        tree = sh.group_of("bins")
        gb = sh.group_of(f"bin-{b1}")
        st = next(iter(sh.stacks()), None)
        c.expect(kinds(tree) == ["bins"] and gb is not None and kinds(gb) == ["bin", "bin"], f"opens apart: the tree alone, the bins beside it ({kinds(tree)}, {kinds(gb) if gb else None})")
        c.expect(st is not None and kinds(st.tool_groups()[0]) == ["mixer"] and st.currentIndex() == 0,
                 "the tools over them, the bins showing; the retired Projects tool left out")

        print("== Bins brought back into the timeline's group")
        # A layout with the bins closed: Window > Bins puts the tree among the timeline's
        # tabs, and a bin opened from it splits a group of its own off beside them (the
        # splitter made for that once went with its groups as soon as it was made).
        sh.quit()
        settle(0.5)
        bare = L.close_panel(L.default(), "bins")
        e.set_preference(LAYOUT, bare)
        sh = Shell(e)
        shells.append(sh)
        settle(1.0)
        timeline_group = sh.group_of("timeline")
        sh.open_panel(P("bins", "bins", "Bins"), next_to="timeline")
        settle(0.3)
        bins = sh.widgets["bins"].instance
        try:
            bins.open_bin(b1)
            raised = None
        except RuntimeError as ex:
            raised = ex
        import gc
        gc.collect()
        settle(0.5)
        gb = sh.group_of(f"bin-{b1}") if f"bin-{b1}" in sh.widgets else None
        c.expect(raised is None and gb is not None and shiboken6.isValid(gb) and gb.isVisible() and kinds(gb) == ["bin"],
                 f"the tree among the timeline's tabs ({kinds(timeline_group) if shiboken6.isValid(timeline_group) else '?'}), a bin opens beside it ({raised or (kinds(gb) if gb else None)})")
        c.expect(all(shiboken6.isValid(sh.group_of(k)) for k in sh.widgets), "and every panel's group is still there")
    finally:
        for s in shells:
            try:
                s.quit()
            except Exception:  # noqa: BLE001
                pass
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        else:
            e.set_preference(LAYOUT, remove=True)
        e.close_project()
    print(f"Bins and tools check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


def shape_of(n):
    if "tabs" in n:
        return [t["id"] for t in n["tabs"]]
    return (n["split"], [shape_of(c) for c in n["children"]])


def nodes(n):
    yield n
    for ch in n.get("children", []):
        yield from nodes(ch)


def shape(layout):
    """A layout's arrangement: its nodes and panels, without sizes."""
    def node(n):
        if "tabs" in n:
            return ("tabs", tuple(t["id"] for t in n["tabs"]))
        return (n["split"], tuple(node(c) for c in n["children"]))
    return [tuple(node(p["root"]) for p in w["pages"]) for w in layout["windows"]]


if __name__ == "__main__":
    main()
