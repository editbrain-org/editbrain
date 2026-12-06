"""The Undo history panel: your steps listed, and any one gone to.

    .venv/bin/python python/undo_history_check.py --dir /tmp/undo-history

The shell check's camera file cut in on V1 and A1, then three markers added, a step each.
- GetSteps lists every step oldest first, each with when it was made and the sequence
  it wrote, answered in a few milliseconds; with a sequence, only that sequence's.
- Window ▸ Tools ▸ Undo history (and the tool strip's button) shows them: the last in
  bold and chosen, a row a step, read and drawn quickly.
- A click two steps back undoes two: the project is at that step, the two after it
  dimmed and still listed; Redo's label is the first of them. A click on the last brings
  both back. Enter on a chosen row goes there too.
- A new edit made two steps back drops the two undone, and is the last row.
- Show ▸ This sequence lists only the steps of the record monitor's sequence.
- A step's time reads as the time of day today, and with its date on another day.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell import actions as A
    from editbrain_shell import tool_strip as TS
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        other = e.add_sequence("another", (24, 1))
        for n, name in enumerate(("one", "two", "three")):
            e.add_marker(seq, (100 + 100 * n) * F, name=name, label=f"marker {name}")

        print("== the engine's list")
        t0 = time.perf_counter()
        got = e.steps()
        ms = (time.perf_counter() - t0) * 1e3
        steps = got["steps"]
        c.expect([s["label"] for s in steps[-3:]] == ["marker one", "marker two", "marker three"] and got["head"] == steps[-1]["n"],
                 f"every step, oldest first, the project at the last ({[s['label'] for s in steps[-4:]]}, head {got['head']})")
        c.expect(all(s["made"] and s["at"] and abs(s["at"] - time.time()) < 600 for s in steps) and steps[-1]["touched"] == [{"id": seq, "kind": "sequence", "name": steps[-1]["touched"][0]["name"]}],
                 f"each with when it was made and what it wrote ({steps[-1]})")
        c.expect(ms < 20, f"answered in {ms:.1f} ms (under 20)")
        only = e.steps(sequence=other)["steps"]
        c.expect(len(only) == 1 and only[0]["touched"][0]["id"] == other and len(e.steps(sequence=seq)["steps"]) < len(steps), f"with a sequence, only its steps ({[s['label'] for s in only]})")
        c.expect(len(e.steps(limit=2)["steps"]) == 2, "the newest two when two are asked for")

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)

        print("== the panel")
        c.expect(("history", "window.history") in TS.TOOLS_ACTION, "the tool strip has it, beside the Inspector")
        run("window.history")
        settle(0.6)
        hp = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "history"), None)
        HP = sys.modules["editbrain_plugin_history"]
        n = len(steps)
        last = hp.table.rowCount() - 1 if hp else -1
        c.expect(hp is not None and hp.table.rowCount() == n + 1 and hp.table.item(0, 0).text() == HP.START and hp.table.item(last, 0).text() == "marker three",
                 f"Window ▸ Tools ▸ Undo history lists the start and every step ({hp and hp.table.rowCount()} rows for {n} steps)")
        c.expect(hp.table.currentRow() == last and hp.table.item(last, 0).font().bold() and not hp.table.item(last - 1, 0).font().bold(), "the step the project is at chosen, in bold")
        t0 = time.perf_counter()
        hp.read()
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(ms < 30, f"read and drawn in {ms:.1f} ms (under 30)")

        # Filled again with a list as long as the panel asks for (200 steps), as after every edit.
        kept, head = hp.rows, hp.head
        hp.rows = [None] + [{"n": k, "label": f"Lift {k}", "at": time.time(), "made": True, "touched": [{"id": 1, "kind": "sequence", "name": "Sequence one"}]} for k in range(1, 201)]
        hp.head = 200
        hp.fill()
        app.processEvents()
        t0 = time.perf_counter()
        hp.fill()
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(ms < 100 and hp.table.rowCount() == 201 and hp.table.currentRow() == 200,
                 f"200 steps listed again in {ms:.0f} ms (under 100: the columns sized once, not at each cell, which took seconds)")
        hp.rows, hp.head = kept, head
        hp.fill()
        app.processEvents()
        hh = hp.table.horizontalHeader()
        hp.table.setFixedWidth(320)  # as narrow as a drawer's or a column's
        settle(0.2)
        shown = [(hh.sectionViewportPosition(k), hh.sectionSize(k)) for k in range(3)]
        c.expect(all(x >= 0 and x + w <= hp.table.viewport().width() + 1 and w >= 40 for x, w in shown) and not hp.table.horizontalScrollBar().isVisible(),
                 f"narrow, every column still shows and nothing scrolls sideways ({shown} in {hp.table.viewport().width()})")
        hp.table.setMinimumWidth(0)
        hp.table.setMaximumWidth(16777215)
        settle(0.2)

        print("== going to a step")
        dim = lambda row: hp.table.item(row, 0).foreground().color().alpha() < 255  # noqa: E731
        vp = hp.table.viewport()
        QTest.mouseClick(vp, QtCore.Qt.MouseButton.LeftButton, pos=hp.table.visualRect(hp.table.model().index(last - 2, 0)).center())
        settle(0.5)
        marks = lambda: [m["name"] for m in e.markers(seq)["markers"]]  # noqa: E731
        redo = e.project(header=True).get("redo")
        c.expect(marks() == ["one"] and hp.head == steps[-3]["n"], f"a click two steps back undoes two ({marks()}, at step {hp.head})")
        c.expect(hp.table.rowCount() == n + 1 and dim(last) and dim(last - 1) and not dim(last - 2) and hp.table.item(last - 2, 0).font().bold(),
                 "the two after it still listed, dimmed; the one gone to in bold")
        c.expect(redo == "marker two", f"Redo brings the first of them back ({redo!r})")
        QTest.mouseClick(vp, QtCore.Qt.MouseButton.LeftButton, pos=hp.table.visualRect(hp.table.model().index(last, 0)).center())
        settle(0.5)
        c.expect(marks() == ["one", "two", "three"] and not dim(last), f"a click on the last brings both back ({marks()})")
        hp.table.selectRow(last - 1)
        hp.table.setFocus()
        run("history.go")
        settle(0.5)
        c.expect(marks() == ["one", "two"], f"Go to the chosen step (Enter) goes there too ({marks()})")

        print("== a new edit from there")
        hp.go(last - 2)
        settle(0.3)
        e.add_marker(seq, 900 * F, name="four", label="marker four")
        settle(0.6)
        labels = [hp.table.item(r, 0).text() for r in range(hp.table.rowCount())]
        c.expect(labels[-2:] == ["marker one", "marker four"] and "marker two" not in labels and not dim(hp.table.rowCount() - 1),
                 f"the steps undone are gone, the new one last ({labels[-3:]})")

        print("== out of sight")
        was = hp.table.rowCount()
        hp.root.hide()
        e.add_marker(seq, 950 * F, name="five", label="marker five")
        settle(0.5)
        c.expect(hp.stale and hp.table.rowCount() == was, f"out of sight, an edit is noted and nothing read or listed ({hp.stale}, {hp.table.rowCount()} rows for {was})")
        hp.root.show()
        settle(0.5)
        last5 = hp.table.rowCount() - 1
        c.expect(not hp.stale and hp.table.rowCount() == was + 1 and hp.table.item(last5, 0).text() == "marker five", "showing again, it reads: the new step listed")
        labels = [hp.table.item(r, 0).text() for r in range(hp.table.rowCount())]
        print("== this sequence only")
        hp.show_changed("sequence")
        settle(0.3)
        c.expect(0 < hp.table.rowCount() < len(labels) and all(seq in [t["id"] for t in r["touched"]] for r in hp.rows if r), f"only the record monitor's sequence's steps ({hp.table.rowCount()} of {len(labels)})")
        hp.show_changed("all")
        settle(0.2)
        c.expect(hp.table.rowCount() == len(labels), "and all of them again")

        print("== a step's time")
        now = time.mktime((2026, 11, 16, 15, 0, 0, 0, 0, -1))
        c.expect(HP.when(now - 3600, now) == "14:00" and HP.when(now - 86400 * 3, now) == "Nov 13, 15:00" and HP.when(None) == "",
                 f"the time today, its date before ({HP.when(now - 3600, now)!r}, {HP.when(now - 86400 * 3, now)!r})")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Undo history check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
