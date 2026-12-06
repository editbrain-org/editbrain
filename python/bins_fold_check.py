"""Panels fold (shell.fold_panel, maximize.PanelFold; shell.fold_bins for the Bins list):
a strip where the group of tabs was, its names along it, what is beside it taking its
room; a click on the strip opens it again.

    .venv/bin/python python/bins_fold_check.py --dir /tmp/bins_fold

- With no bin open beside it the list folds beside the monitors, which take its width.
- Folded: the list out of sight, a strip the header's height wide in its place, the open
  bin wider by the rest, the monitors where they were.
- The layout kept meanwhile has the list's width back and says it is folded; built again
  from it (as at the next start), the list is folded again at the same sizes.
- A click on the strip opens it at the width it had; so does asking for the Bins panel.
- A panel maximized with the list folded: the strip stays one strip, and put back, the
  list is folded as it was left.
- The last bin beside it closed: the list opens again.
- The list alone in a stack of its own, the bins beside the stack: it folds the same.
- Any panel folds, from the button in its header: the timeline to a strip across, the
  source monitor to one down; the last one showing in its split stays, and says why.
- Several folded together are kept with the layout and built again from it.
- Playing, a fold that would resize a monitor is refused; the Bins list beside its bins folds.
- The open bins fold with the list folded already: the bin area closes to its two strips,
  the monitors beside it taking the room; kept with the layout, built again from it, and
  opened again at the width it had.
- Folded that way with the keys in the bin: the keys go to a panel showing beside the
  area, and no room is left empty.
"""

import argparse
import copy
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402

CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.maximize import PanelFold, FoldStrip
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

    def run(name, **args):
        return A.run(A.Context(sh, sh.focused_panel()), {"action": name, "args": args} if args else name)

    def click(w):
        pos = QtCore.QPointF(w.width() / 2, w.height() / 2)
        QtWidgets.QApplication.sendEvent(w, QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress, pos, QtCore.QPointF(w.mapToGlobal(pos.toPoint())),
                                                              QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))

    def folded(layout):
        return [p.get("folded") for p in L.panels(layout) if p["kind"] == "bins"]

    def diff(x, y, at=""):
        """Where two layouts differ, in a few words."""
        if isinstance(x, dict) and isinstance(y, dict):
            return "; ".join(d for k in sorted(set(x) | set(y)) if (d := diff(x.get(k), y.get(k), f"{at}.{k}")))
        if isinstance(x, list) and isinstance(y, list) and len(x) == len(y) and any(isinstance(v, (dict, list)) for v in x):
            return "; ".join(d for i, (p, q) in enumerate(zip(x, y)) if (d := diff(p, q, f"{at}[{i}]")))
        return "" if x == y else f"{at}: {x} not {y}"

    saved = e.preferences(LAYOUT).get(LAYOUT)
    sh = None
    try:
        _seq, clip = cut(e, a.dir)
        b1 = e.add_object("editbrain.bin", {"editbrain.name": "Scene 36", CONTENTS: [clip]})
        b2 = e.add_object("editbrain.bin", {"editbrain.name": "Scene 37", CONTENTS: [clip]})
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.2)
        win = sh.windows[0]
        bins = sh.widgets["bins"].instance
        side = int(sh.theme.size("header_h"))

        def strips():
            return [s for s in win.findChildren(PanelFold) if s.isVisible()]

        def split_of(layout, pid):
            """The sizes of the split holding panel `pid`'s group."""
            wi, pi, path, _ = L.find(layout, pid)
            return L.at(layout["windows"][wi]["pages"][pi]["root"], path[:-1])["sizes"]

        def names(s):
            s.spans()
            return [n for _, n in s.names]

        print("== no bin open beside it")
        rec_w = sh.widgets["record"].width() + sh.widgets["source"].width()
        run("shell.fold_bins")
        settle(0.4)
        st = strips()
        c.expect(len(st) == 1 and not sh.widgets["bins"].isVisible() and names(st[0]) == ["Bins"], "the list folds beside the monitors, a strip named Bins in its place")
        c.expect(sh.widgets["record"].width() + sh.widgets["source"].width() > rec_w + 50, "the monitors take its width")
        run("shell.fold_bins")
        settle(0.4)
        c.expect(not strips() and sh.widgets["bins"].isVisible() and abs(sh.widgets["record"].width() + sh.widgets["source"].width() - rec_w) <= 2, "the action again opens it, the monitors as they were")

        print("== folded")
        bins.open_bin(b1)
        bins.open_bin(b2)
        settle(0.4)
        tree, g1, rec = sh.group_of("bins"), sh.group_of(f"bin-{b1}"), sh.widgets["record"]
        tree_w, bin_w, rec_w = tree.width(), g1.width(), rec.width()
        before = copy.deepcopy(sh.snapshot())  # a copy: the layout's panels are the shell's own
        run("shell.fold_bins")
        settle(0.4)
        c.expect(sh.bins_strip() is not None, "the action folds it")
        st = strips()
        c.expect(len(st) == 1 and not tree.isVisible() and st[0].width() == side and names(st[0]) == ["Bins"],
                 f"the list out of sight, a strip in its place named Bins, the header's height wide ({side} px)")
        c.expect(abs(g1.width() - (bin_w + tree_w - side)) <= 2, f"the open bin wider by the rest ({bin_w} to {g1.width()}, the list was {tree_w})")
        c.expect(rec.width() == rec_w, f"the monitors where they were ({rec.width()}, was {rec_w})")
        c.expect((sh.focused_panel() or {}).get("kind") != "bins", "the keys are not left with a list out of sight")
        win.grab().save(os.path.join(a.dir, "folded.png"))

        print("== kept with the layout")
        kept = copy.deepcopy(sh.snapshot())
        c.expect(folded(kept) == [True], "the layout says the list is folded")
        plain = copy.deepcopy(kept)
        for p in L.panels(plain):
            p.pop("folded", None)
        c.expect(plain == before, f"and keeps the sizes of the list open, not the strip's ({diff(plain, before)})")
        sh.apply(copy.deepcopy(kept))
        settle(0.6)
        tree, g1 = sh.group_of("bins"), sh.group_of(f"bin-{b1}")
        st = strips()
        c.expect(len(st) == 1 and not tree.isVisible() and abs(g1.width() - (bin_w + tree_w - side)) <= 2,
                 f"built again from it, the list is folded at the same sizes (the bin {g1.width()})")
        c.expect(sh.snapshot() == kept, "and the layout is the same again")

        print("== opened again")
        click(st[0])
        settle(0.4)
        c.expect(not strips() and tree.isVisible() and abs(tree.width() - tree_w) <= 2 and abs(g1.width() - bin_w) <= 2,
                 f"a click on the strip: the list at the width it had ({tree.width()}, was {tree_w}; the bin {g1.width()}, was {bin_w})")
        c.expect(sh.snapshot() == before, f"the layout as before it folded ({diff(sh.snapshot(), before)})")
        run("shell.fold_bins", folded=True)
        settle(0.3)
        run("window.bins")
        settle(0.4)
        c.expect(not strips() and tree.isVisible(), "the Bins panel asked for: it opens")

        print("== with a panel maximized")
        run("shell.fold_bins", folded=True)
        settle(0.3)
        kept = copy.deepcopy(sh.snapshot())
        run("shell.expand_panel", panel="timeline")
        settle(0.5)
        every = [s for s in win.findChildren(FoldStrip) if s.isVisible()]
        named = [n for s in every for n in names(s)]
        c.expect(sh.expanded is not None and not tree.isVisible() and all(names(s) for s in every) and named.count("Bins") == 1,
                 f"the timeline maximized: the rest folded as ever, no strip empty, Bins named once ({[names(s) for s in every]})")
        c.expect(sh.snapshot() == kept, "the layout kept meanwhile is the one to put back")
        run("shell.expand_panel")
        settle(0.5)
        c.expect(sh.expanded is None and len(strips()) == 1 and not tree.isVisible() and sh.snapshot() == kept, "put back: the list folded as it was left")
        run("shell.expand_panel", panel="bins")
        settle(0.5)
        c.expect(sh.expanded is not None and tree.isVisible() and not strips(), "the Bins list itself maximized: it opens to fill the window")
        run("shell.expand_panel")
        settle(0.5)

        print("== the last bin beside it closed")
        run("shell.fold_bins", folded=True)
        settle(0.3)
        c.expect(len(strips()) == 1, "folded again")
        sh.close_in_place([f"bin-{b1}", f"bin-{b2}"])
        settle(0.5)
        tree = sh.group_of("bins")
        c.expect(not strips() and tree.isVisible() and folded(sh.snapshot()) == [None], "the list opens again, and the layout says so")

        print("== the list alone in a stack of its own, the bins beside the stack")
        own = copy.deepcopy(before)
        for w in own["windows"]:
            for page in w["pages"]:
                for path, g in list(L.groups(page["root"])):
                    if path and any(t["kind"] == "bins" for t in g["tabs"]):
                        L.at(page["root"], path[:-1])["children"][path[-1]] = L.stack(g)
        sh.apply(copy.deepcopy(own))
        settle(0.6)
        tree, g1 = sh.group_of("bins"), sh.group_of(f"bin-{b1}")
        c.expect(type(tree.parentWidget()).__name__ == "Stack" and tree.parentWidget().count() == 1 and g1.parentWidget() is tree.parentWidget().parentWidget(),
                 "the layout is built so: the list in a stack, the bins beside it")
        own = copy.deepcopy(sh.snapshot())
        tree_w, bin_w = tree.width(), g1.width()
        run("shell.fold_bins")
        settle(0.4)
        st = strips()
        c.expect(len(st) == 1 and not tree.isVisible() and abs(g1.width() - (bin_w + tree_w - side)) <= 2,
                 f"it folds there too: a strip, the open bin wider by the rest ({bin_w} to {g1.width()})")
        kept = copy.deepcopy(sh.snapshot())
        plain = copy.deepcopy(kept)
        for p in L.panels(plain):
            p.pop("folded", None)
        c.expect(folded(kept) == [True] and plain == own, f"kept folded, its stack not taken for a closed one ({diff(plain, own)})")
        run("shell.show_bins")
        settle(0.3)
        c.expect(len(strips()) == 1 and not tree.isVisible(), "the bins asked for: the list stays folded")
        sh.apply(copy.deepcopy(kept))
        settle(0.6)
        tree, g1 = sh.group_of("bins"), sh.group_of(f"bin-{b1}")
        st = strips()
        c.expect(len(st) == 1 and not tree.isVisible() and sh.snapshot() == kept, "built again from it, the list is folded")
        click(st[0])
        settle(0.4)
        c.expect(not strips() and tree.isVisible() and abs(tree.width() - tree_w) <= 2 and sh.snapshot() == own,
                 f"a click on the strip: the list at the width it had ({tree.width()}, was {tree_w}; {diff(sh.snapshot(), own)})")

        print("== any panel: the timeline, from its header")
        tl, rec = sh.widgets["timeline"], sh.widgets["record"]
        g = sh.group_of("timeline")
        tl_h, rec_h = g.height(), rec.height()
        own = copy.deepcopy(sh.snapshot())
        c.expect(g.fold.isVisible() and g.fold.toolTip(), "every group's header has the fold button")
        g.fold.click()
        settle(0.4)
        st = strips()
        c.expect(len(st) == 1 and not tl.isVisible() and not st[0].vertical and st[0].height() == side and names(st[0]) == ["Timeline"],
                 f"clicked: the timeline out of sight, a strip across in its place ({side} px tall) named Timeline")
        c.expect(rec.height() > rec_h + tl_h - side - 40, f"what is above takes its height (the record monitor {rec_h} to {rec.height()})")
        kept = copy.deepcopy(sh.snapshot())
        c.expect([p["id"] for p in L.panels(kept) if p.get("folded")] == ["timeline"] and split_of(kept, "timeline") == split_of(own, "timeline"),
                 f"the layout says so and keeps its height open ({split_of(kept, 'timeline')}, open {split_of(own, 'timeline')})")
        sh.show_panel("timeline")
        settle(0.4)
        c.expect(not strips() and tl.isVisible() and abs(g.height() - tl_h) <= 2 and sh.snapshot() == own, f"the timeline asked for: open at the height it had ({g.height()}, was {tl_h})")

        print("== a monitor, and the last one showing")
        src = sh.widgets["source"]
        gs, gr = sh.group_of("source"), sh.group_of("record")
        src_w, rec_w = gs.width(), gr.width()
        run("shell.fold_panel", panel="source")
        settle(0.4)
        st = strips()
        c.expect(len(st) == 1 and not src.isVisible() and names(st[0])[0].startswith("Source") and abs(gr.width() - (rec_w + src_w - side)) <= 2,
                 f"the source monitor folded: the record monitor has its width ({rec_w} to {gr.width()})")
        said = []
        say, sh.say = sh.say, lambda text: said.append(text)
        run("shell.fold_panel", panel="record")
        settle(0.3)
        sh.say = say
        c.expect(len(strips()) == 1 and rec.isVisible() and any("stays" in x for x in said), f"the record monitor beside it stays, nothing left to take its room, and the shell says why ({said})")
        click(st[0])
        settle(0.4)
        c.expect(not strips() and src.isVisible() and abs(gs.width() - src_w) <= 2 and sh.snapshot() == own, f"a click on the strip: the source monitor at the width it had ({gs.width()}, was {src_w})")

        print("== several folded, kept with the layout")
        run("shell.fold_panel", panel="timeline", folded=True)
        run("shell.fold_bins", folded=True)
        run("shell.fold_panel", panel="source", folded=True)
        settle(0.5)
        c.expect(len(strips()) == 3, f"the timeline, the Bins list and the source monitor folded together ({len(strips())} strips)")
        win.grab().save(os.path.join(a.dir, "several.png"))
        kept = copy.deepcopy(sh.snapshot())
        c.expect(all(split_of(kept, pid) == split_of(own, pid) for pid in ("timeline", "bins", "source")),
                 f"the layout keeps each one's size as open ({[split_of(kept, pid) for pid in ('timeline', 'bins', 'source')]})")
        sh.apply(copy.deepcopy(kept))
        settle(0.8)
        c.expect(len(strips()) == 3 and sh.snapshot() == kept, f"built again from it: the three folded, the layout the same ({diff(sh.snapshot(), kept)})")
        for pid in ("source", "timeline", "bins"):
            run("shell.fold_panel", panel=pid, folded=False)
        settle(0.5)
        c.expect(not strips() and sh.snapshot() == own, f"all opened: the layout as it was ({diff(sh.snapshot(), own)})")

        print("== while playing")
        e.play_sequence(_seq)
        e.set_monitor("record")
        e.play()
        t0 = time.perf_counter()
        while not sh.playing and time.perf_counter() - t0 < 3:
            settle(0.05)
        run("shell.fold_panel", panel="timeline", folded=True)
        settle(0.3)
        c.expect(sh.playing and not strips() and sh.widgets["timeline"].isVisible(), "the timeline stays: its fold would resize the monitors")
        run("shell.fold_bins", folded=True)
        settle(0.3)
        c.expect(sh.playing and len(strips()) == 1 and not sh.group_of("bins").isVisible(), "the Bins list folds: only the bins beside it change")
        e.pause()
        settle(0.4)
        run("shell.fold_bins", folded=False)
        settle(0.3)

        print("== the whole bin area folded")
        # The list folded already, the open bins fold too: the bin area closes to its two
        # strips, and the monitors beside it take the room.
        bid = f"bin-{b1}"
        g1 = sh.group_of(bid)
        if g1 is None or not g1.isVisible():
            bins.open_bin(b1)
            settle(0.4)
            g1 = sh.group_of(bid)
        tree, rec = sh.group_of("bins"), sh.widgets["record"]
        area = sh.bin_area_of(g1)
        open_layout = copy.deepcopy(sh.snapshot())
        area_w, mon_w = area.width(), rec.width() + sh.widgets["source"].width()
        run("shell.fold_bins", folded=True)
        settle(0.3)
        said = []
        say, sh.say = sh.say, lambda text: said.append(text)
        run("shell.fold_panel", panel=bid, folded=True)
        settle(0.4)
        sh.say = say
        st = strips()
        c.expect(len(st) == 2 and not tree.isVisible() and not g1.isVisible() and not any("stays" in x for x in said),
                 f"the open bins fold with the list folded already: two strips, nothing refused ({len(st)} strips; {said})")
        c.expect(area.width() <= 2 * side + 12 and rec.width() + sh.widgets["source"].width() >= mon_w + area_w - 2 * side - 16,
                 f"the bin area is its two strips, and the monitors beside it have the rest (area {area_w} to {area.width()}, monitors {mon_w} to {rec.width() + sh.widgets['source'].width()})")
        kept = copy.deepcopy(sh.snapshot())
        c.expect({"bins", bid} <= {p["id"] for p in L.panels(kept) if p.get("folded")} and all(abs(x - y) <= 3 for x, y in zip(split_of(kept, bid), split_of(open_layout, bid))),
                 f"the layout says both are folded and keeps the area's sizes open ({split_of(kept, bid)}, open {split_of(open_layout, bid)})")
        sh.apply(copy.deepcopy(kept))
        settle(0.8)
        g1, tree = sh.group_of(bid), sh.group_of("bins")
        c.expect(len(strips()) == 2 and not g1.isVisible() and not tree.isVisible() and sh.bin_area_of(g1).width() <= 2 * side + 12,
                 f"built again from that layout: both folded, the area its strips ({len(strips())} strips, {sh.bin_area_of(g1).width()} px)")
        click(next(x for x in strips() if x.group is g1))
        settle(0.4)
        c.expect(g1.isVisible() and len(strips()) == 1 and abs(sh.bin_area_of(g1).width() - area_w) <= 4,
                 f"a click on the bins' strip: they open, the area as wide as it was, the list still folded ({sh.bin_area_of(g1).width()}, was {area_w})")
        run("shell.fold_bins", folded=False)
        settle(0.4)
        c.expect(not strips() and tree.isVisible() and abs(rec.width() + sh.widgets["source"].width() - mon_w) <= 4, "the list opened: everything as it was")

        print("== the whole bin area folded, the keys in the bin")
        # The bin folded last has the keys: they go to a panel showing beside the area,
        # and the monitors take the room all the same.
        run("shell.fold_bins", folded=True)
        settle(0.3)
        sh.show_panel(bid)
        settle(0.2)
        said = []
        say, sh.say = sh.say, lambda text: said.append(text)
        run("shell.fold_panel", panel=bid, folded=True)
        settle(0.4)
        sh.say = say
        now = sh.focused_panel() or {}
        c.expect(len(strips()) == 2 and not said and now.get("id") != bid and now.get("kind") != "bins",
                 f"folded with the keys in it: two strips, nothing said, the keys with a panel showing ({len(strips())} strips; {said}; {now.get('id')})")
        c.expect(area.width() <= 2 * side + 12 and rec.width() + sh.widgets["source"].width() >= mon_w + area_w - 2 * side - 16,
                 f"the bin area is its two strips, no room left empty beside them (area {area.width()}, monitors {mon_w} to {rec.width() + sh.widgets['source'].width()})")
        run("shell.fold_panel", panel=bid, folded=False)
        run("shell.fold_bins", folded=False)
        settle(0.4)
        c.expect(not strips() and abs(rec.width() + sh.widgets["source"].width() - mon_w) <= 4, "opened again: everything as it was")
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
        e.set_preference(LAYOUT, saved) if saved is not None else e.set_preference(LAYOUT, remove=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Bins fold check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
