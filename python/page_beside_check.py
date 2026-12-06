"""The Page beside the bins, and tools never a dead end.

    .venv/bin/python python/page_beside_check.py --dir /tmp/page_beside

- The Page is used with the bins (takes are dropped on it from a bin), so it opens
  beside the bin area, never over it: Page and bins show at once, from the Window menu
  and from the tool strip, whose Page button stays.
- A layout holding the Page among the tools over the bins (as one could be saved) has
  it taken out to beside them when it loads.
- In a window with no tool strip, tools over the bins keep their tabs, and a Bins button
  brings the bins back (with no strip and no tabs there was no way back).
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

# Two windows as a person had them: the monitors and timeline in one; in the other Help
# and Keyboard, and over the bin area (the tree and a bin) the Page; the other tools.
TWO_WINDOWS = {"windows": [
    {"screen": "", "state": "normal", "geometry": [0, 0, 1600, 900], "page": 0, "pages": [{"title": "Edit", "root": L.split("v", [
        L.split("h", [L.tabs(L.panel("source", "monitor", "Source", monitor="source")),
                      L.tabs(L.panel("record", "monitor", "Record", monitor="record"))], (800, 800)),
        L.tabs(L.panel("timeline", "timeline", "Timeline"))], (500, 400))}]},
    {"screen": "", "state": "normal", "geometry": [40, 40, 1600, 900], "page": 0, "pages": [{"root": L.split("h", [
        L.split("stack", [L.tabs(L.panel("bins", "bins", "Bins")),
                          L.tabs(L.panel("help", "help", "Help"), L.panel("keyboard", "keyboard", "Keyboard"), L.panel("pages", "pages", "Page"), current=2)],
                (1, 1)),
        L.tabs(L.panel("projects", "projects", "Projects"), L.panel("inspector", "inspector", "Inspector"))], (900, 700))}]},
]}


def kinds_in(node):
    return {t["kind"] for _, g in L.groups(node) for t in g["tabs"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Group, Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def shown(sh, pid):
        h = sh.widgets.get(pid)
        return h is not None and h.isVisible()

    print("== the layout")
    fixed = L.bins_and_tools(copy.deepcopy(TWO_WINDOWS))
    root = fixed["windows"][1]["pages"][0]["root"]
    spath = L.area_path(root, "bins")
    over = L.at(root, spath)["children"][1] if spath is not None else {"tabs": []}
    c.expect("pages" not in {t["kind"] for t in over.get("tabs", [])} and "pages" in kinds_in(root),
             "a Page among the tools over the bins is taken out, beside them")
    c.expect(L.bins_and_tools(copy.deepcopy(fixed)) == fixed, "and the layout stays so")
    sh = None
    saved = e.preferences(LAYOUT).get(LAYOUT)
    try:
        seq, _clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()

        print("== from the default layout")
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        A.run(A.Context(sh, sh.focused_panel()), "window.page")
        settle(0.8)
        c.expect(shown(sh, "pages") and shown(sh, "bins"), f"Window ▸ Panels ▸ Page: the Page and the bins both showing ({shown(sh, 'pages')}, {shown(sh, 'bins')})")
        lay = sh.snapshot()
        root = lay["windows"][0]["pages"][0]["root"]
        spath = L.area_path(root, "bins")
        kids = L.at(root, spath)["children"] if spath is not None else []
        over = kids[1] if len(kids) > 1 else {"tabs": []}
        c.expect("pages" not in {t["kind"] for t in over.get("tabs", [])}, "not among the tools over the bins")
        strip = sh.windows[0].tool_strip
        q = strip.buttons.get("pages")
        c.expect(q is not None and q.isVisible(), "the tool strip's Page button stays")
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.5)
        c.expect(shown(sh, "pages"), "a tool shown over the bins leaves the Page showing")
        sh.show_bins()
        settle(0.3)
        c.expect(shown(sh, "pages") and shown(sh, "bins"), "and Bins again: both still showing")
        sh.quit()
        settle(0.5)

        print("== two windows, the second with no tool strip")
        e.set_preference(LAYOUT, TWO_WINDOWS)
        sh = Shell(e)
        settle(1.8)
        c.expect(shown(sh, "pages") and shown(sh, "bins"), f"the saved Page over the bins: now beside them, both showing ({shown(sh, 'pages')}, {shown(sh, 'bins')})")
        win = sh.windows[1]
        tg = next((g for g in win.findChildren(Group) if g.tools), None)
        c.expect(tg is not None, "the second window has tools over its bins")
        if tg is not None:
            tg.setCurrentIndex(0)
            sh.reveal(tg)
            settle(0.3)
            c.expect(tg.tabBar().isVisible() and tg.bins_button.isVisible(), "with no tool strip there: their tabs show, and a Bins button")
            tg.bins_button.click()
            settle(0.3)
            c.expect(shown(sh, "bins"), "the Bins button brings the bins back")
        tg0 = [g for g in sh.windows[0].findChildren(Group) if g.tools]
        c.expect(all(not g.tabBar().isVisible() and not g.bins_button.isVisible() for g in tg0),
                 "in the window with the tool strip, the tools' tabs are the strip, as before")
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
        e.set_preference(LAYOUT, saved) if saved is not None else e.set_preference(LAYOUT, remove=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Page beside check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
