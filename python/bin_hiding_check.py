"""Hiding bins: who made each bin, each person's own view of them, Hide from others.

    .venv/bin/python python/bin_hiding_check.py --dir /tmp/hiding

Two engines of the check's own, as Check A and Check B, in one project, and a shell offscreen:
- A bin records who made it; one from before (made_by empty) is everyone's.
- B's Hide bins I didn't make leaves out A's bin, not the old one; Hide from my
  view on a folder leaves out it and the bin in it; Show in my view brings them back.
- A's Hide from others hides A's bin from Check B whatever B's view, one undo step;
  Check B can't hide A's bin or the old one from others.
- Show all shows everything, still saying why each would be hidden.
- B's view follows Check B to another machine (a third engine named Check B).
- A hidden bin's clip still answers by id.
- The shell: the tree leaves hidden bins out and notes how many; Show all dims them
  with the reason as the tip; the right-click menu offers the commands.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from m7_shell_check import Check  # noqa: E402
from project_locks_check import start, until  # noqa: E402

BIN = "editbrain.bin"


def why(e, b):
    return e.bin_view()["bins"][str(b)]["why"]


def refused(f):
    try:
        f()
    except Exception as ex:  # noqa: BLE001
        return str(ex)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    c = Check()
    procs = []
    try:
        ps, S = start(d, "a")
        pk, K = start(d, "b")
        procs += [ps, pk]
        S.set_user_name("Check A")
        K.set_user_name("Check B")
        path = os.path.join(d, "Shared.ebp")

        print("== who made each bin")
        S.open_project(path)
        clip = S.add_object("editbrain.clip", {"editbrain.name": "Shot 1"})
        sams = S.add_object(BIN, {"editbrain.name": "A's bin", "editbrain.contents": [clip]})
        old = S.add_object(BIN, {"editbrain.name": "Old bin", "editbrain.contents": [], "editbrain.made_by": ""})
        S.let_go(sams)
        S.let_go(old)
        K.open_project(path)
        folder = K.add_object("editbrain.folder", {"editbrain.name": "B's folder"})
        kims = K.add_object(BIN, {"editbrain.name": "B's bin", "editbrain.contents": [], "editbrain.parent": folder})
        v = K.bin_view()
        names = {sams: "A's bin", old: "Old bin", kims: "B's bin"}
        missing = [names[b] for b in names if str(b) not in v["bins"]]
        if missing:  # said by name before the lookup below fails on it
            print(f"  B's view lacks {missing}: it has {sorted(x.get('name', '?') for x in v['bins'].values())}")
        made = {b: v["bins"][str(b)]["made_by"] for b in (sams, old, kims)}
        c.expect(made == {sams: "Check A", old: "", kims: "Check B"} and v["user"] == "Check B", f"each bin says who made it, the old one nobody ({made})")
        c.expect(v["count"] == 0 and not any(b["why"] for b in v["bins"].values()), "nothing hidden to start")

        print("== B's own view")
        K.set_bin_view(not_mine=True)
        c.expect(why(K, sams) == "Not yours" and why(K, old) == "" and why(K, kims) == "", f"Hide bins I didn't make: A's left out, the old one stays ({why(K, sams)!r}, {why(K, old)!r})")
        c.expect(K.bin_view()["count"] == 1, "one hidden")
        c.expect(why(S, sams) == "" and S.bin_view()["count"] == 0, "A's view is A's own: nothing hidden there")
        K.set_bin_view(hide=[folder])
        c.expect(why(K, folder) == "Hidden by you" and why(K, kims) == "Hidden by you" and K.bin_view()["count"] == 2,
                 f"a folder hidden hides the bin in it ({why(K, kims)!r}, count {K.bin_view()['count']})")
        K.set_bin_view(unhide=[folder])
        c.expect(why(K, kims) == "" and K.bin_view()["hidden"] == [], "Show in my view brings them back")
        # A's bin written by A's engine as it can (nothing waits for the disk), B's
        # engine reads it within its next look (half a second).
        got, secs = until(lambda: len(K.objects(ids=[clip])) == 1, 3)
        c.expect(bool(got), f"a hidden bin's clip still answers by id ({secs:.1f} s)")

        print("== Hide from others")
        K.set_bin_view(not_mine=False)
        S.hide_from_others([sams])
        seen, secs = until(lambda: why(K, sams) == "Hidden from others by Check A", 5)
        c.expect(bool(seen), f"Check A hides A's bin from others: Check B no longer sees it, not even with not-mine off ({secs:.1f} s)")
        c.expect(why(S, sams) == "", "Check A still sees it")
        w = refused(lambda: K.hide_from_others([sams]))
        c.expect("made by Check A" in w, f"Check B can't hide A's bin from others ({w!r})")
        w = refused(lambda: S.hide_from_others([old]))
        c.expect("everyone's" in w, f"nobody can hide the old bin from others ({w!r})")
        K.set_bin_view(show_all=True)
        v = K.bin_view()
        c.expect(v["count"] == 0 and v["bins"][str(sams)]["why"] == "Hidden from others by Check A", f"Show all: nothing hidden, still saying why ({v['count']})")
        S.undo()
        seen, secs = until(lambda: why(K, sams) == "", 5)
        c.expect(bool(seen), f"A's undo takes it back: Check B sees it again ({secs:.1f} s)")

        print("== B's view follows Check B")
        K.set_bin_view(show_all=False, not_mine=True)
        K.close_project()
        pk.terminate()
        pk.wait(10)
        procs.remove(pk)
        pk2, K2 = start(d, "b-laptop")
        procs.append(pk2)
        K2.set_user_name("Check B")
        K2.open_project(path)
        v = K2.bin_view()
        c.expect(v["not_mine"] and why(K2, sams) == "Not yours", f"on another machine, B's view is the same ({v['not_mine']}, {why(K2, sams)!r})")
        K2.close_project()

        print("== the shell")
        shell_part(c, d, S, path, sams, old, procs)
        S.close_project()
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except Exception:  # noqa: BLE001
                p.kill()
        shutil.rmtree(d, ignore_errors=True)
    print(f"Bin hiding check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


def shell_part(c, d, S, path, sams, old, procs):
    """B's shell, offscreen, on a third engine named Check B."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6 import QtWidgets

    from editbrain_shell import actions as AC
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    pc, C = start(d, "b-shell")
    procs.append(pc)
    C.set_user_name("Check B")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    C.set_preference("shell.layout", L.default())
    sh = Shell(C)
    settle(1.0)
    ctx = AC.Context(sh, None)
    try:
        AC.ACTIONS["project.open"].fn(ctx, path=path)
        settle(0.5)
        tree = next(h.instance for pid, h in sh.widgets.items() if h.panel["kind"] == "bins")
        tree.reload()
        settle(0.2)
        names = [tree.tree.topLevelItem(i).text(0) for i in range(tree.tree.topLevelItemCount())]
        c.expect(sams not in tree.items and old in tree.items, f"B's tree leaves out A's bin (not mine), keeps the old one ({names})")
        c.expect(any("1 bin hidden" in n for n in names), f"the foot says one is hidden ({names[-1:]})")
        tree.show_all()
        settle(0.2)
        it = tree.items.get(sams)
        c.expect(it is not None and "Not yours" in it.toolTip(0), f"Show all: shown, the tip saying why ({it.toolTip(0) if it else None!r})")
        c.expect(it is not None and it.foreground(0).color() != tree.tree.palette().text().color(), "dimmed")
        c.expect(not any("hidden" in tree.tree.topLevelItem(i).text(0) for i in range(tree.tree.topLevelItemCount())), "no count while all show")
        tree.tree.clearSelection()
        tree.items[old].setSelected(True)
        tree.hide()
        settle(0.2)
        c.expect(C.bin_view()["bins"][str(old)]["why"] == "Hidden by you", "Hide from my view from the shell")
        tree.items[old].setSelected(True)
        tree.unhide()
        tree.show_all()
        settle(0.2)
        c.expect(old in tree.items and sams not in tree.items and not C.bin_view()["show_all"], "shown again, and Show all off again")
        C.set_bin_view(not_mine=False)
        C.close_project()
    finally:
        sh.close()
        settle(0.3)


if __name__ == "__main__":
    main()
