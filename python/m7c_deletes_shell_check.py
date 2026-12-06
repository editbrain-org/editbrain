"""Careful deletes in the shell: the Project media tab's Move to Trash and the Projects
and libraries window's Delete with media.

    .venv/bin/python python/m7c_deletes_shell_check.py --dir /tmp/m7dels

With H.264 copies cut in, in a bin only, and used nowhere, a DNxHR original used in
place, a file another project holds, and a render: on the Project media tab, Delete moves an
unused copy to the Trash after asking; a file cut in is refused, saying where; one in a
bin asks, naming the bin, and stays if put away; the original in place is refused.
Delete with media (Shift+Delete) shows the dialog from the engine's dry run: the
counts, the shared file to tick, the rendered files kept unless unticked, and Move all
to Trash only once the name is typed; done, the project and its copies go and the rest
stays. A file put in the library's folder by hand is said above the files, so is one used where it lies, and Take them
in… ingests it where it is. Everything put in the Trash is taken out again.
"""

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, prune_project_libraries  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from m7c_deletes_check import make  # noqa: E402

LIBRARIES = test_media("m7f")
prune_project_libraries(os.path.dirname(LIBRARIES), "shell deletes A", "shell deletes B")  # the libraries its projects of runs before were given
FLICKS = 705_600_000
F = FLICKS * 1001 // 24000
CONTENTS = "editbrain.contents"



def same(path):
    """A path as the engine and this check both name it: separators and case as the system
    has them (on Windows the engine names a file with backslashes where this check joined
    it with a slash)."""
    return os.path.normcase(os.path.realpath(path))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import deletes as D
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    os.makedirs(a.dir, exist_ok=True)
    src = make(a.dir)
    out = os.path.join(a.dir, "out")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    st = e.status()
    was = CM.output_was(st)
    library = fresh_library(LIBRARIES)
    trashed, shells = [], []

    def project(name):
        p = os.path.join(a.dir, name + ".ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(p + ext):
                os.remove(p + ext)
        shutil.rmtree(os.path.splitext(p)[0] + " Bins", ignore_errors=True)
        return p

    try:
        e.set_output(folder=out, takeover=True)
        e.close_project()
        jobs = e.ingest(library, list(src.values()))
        keys, t0 = {}, time.time()
        while time.time() - t0 < 300 and len(keys) < len(jobs):
            for j in e.status().ingest:
                for w in jobs:
                    if j.library == w["library"] and j.job == w["job"] and j.state in ("done", "rejected", "failed"):
                        keys[same(w["source"])] = j.key
            time.sleep(0.2)
        k = {n: keys[same(p)] for n, p in src.items()}
        listed = {m.key: m.path for m in e.list_media(library)}
        b_path = project("shell deletes B")
        e.open_project(b_path)
        e.add_object("editbrain.bin", {"editbrain.name": "B bin", CONTENTS: [e.add_clip("shared", k["shared"])]})
        e.close_project()
        a_path = project("shell deletes A")
        e.open_project(a_path)
        # The library A's own, so the Project media tab lists all of it (another library's
        # files it lists only as A uses them).
        e.adopt_library(next(lib["id"] for lib in e.libraries() if lib["path"] == library))
        seq = e.add_sequence("A cut", (24000, 1001), size=(1920, 1080))
        v1 = e.add_track(seq, "video", "V1")
        clips = {n: e.add_clip(n, k[n]) for n in ("inplace", "cam", "binned", "shared")}
        e.add_object("editbrain.bin", {"editbrain.name": "A bin", CONTENTS: list(clips.values())})
        for i, n in enumerate(("inplace", "cam", "shared")):
            e.edit_source("overwrite", seq, clips[n], ["V1"], 0, 24 * F, i * 24 * F, patch={"V1": v1})
        job = e.render(seq, "H.264", 0, 24, bin="Renders")
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next(r for r in e.status().renders if r.id == job)
            if j.state in ("failed", "cancelled") or "Renders" in j.note:
                break
            time.sleep(0.1)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        shells.append(sh)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(test, secs=3.0):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if test():
                    return True
                time.sleep(0.01)
            return False

        tctx = None  # the Project media tab's: the media commands are run from it

        def run(action, /, **args):
            return A.ACTIONS[action].fn(tctx or A.Context(sh, sh.focused_panel()), **args)

        def refused(action, /, **args):
            try:
                run(action, **args)
                return None
            except Exception as ex:  # noqa: BLE001
                return str(ex)

        settle(1.0)
        # What the tab asks of the engine, it asks on threads of its own: none of it on
        # the shell's own thread (with a feature's library on a NAS each takes seconds).
        waited = []
        own = sh.engine
        kept = {n: getattr(own, n) for n in ("project_media", "take_in_media", "outside")}

        def watched(n):
            def call(*a, **k):
                waited.append(n)
                return kept[n](*a, **k)
            return call
        for n in kept:
            setattr(own, n, watched(n))
        run("bin.project_media")
        h = sh.widgets["project_media"]
        p = h.instance
        tctx = A.Context(sh, h.panel)
        until(lambda: p.table.topLevelItemCount() >= 4, 10)

        def choose(*names):
            p.table.clearSelection()
            for i in range(p.table.topLevelItemCount()):
                it = p.table.topLevelItem(i)
                if it.data(0, 256) in [k[n] for n in names]:
                    it.setSelected(True)
            settle(0.1)

        print("== the Project media tab")
        c.expect(type(p).keys.get("delete") == "media.trash", "Delete is bound there")
        choose("unused")
        sh.answers = [None]
        run("media.trash")
        c.expect(not sh.answers and os.path.exists(listed[k["unused"]]), "Delete asks; put away, nothing goes")
        sh.answers = ["trash"]
        t0 = time.perf_counter()
        done = run("media.trash")
        ms = (time.perf_counter() - t0) * 1e3
        trashed.extend(r["trashed"] for r in done or [] if r["trashed"])
        settle(0.3)
        c.expect(done and not os.path.exists(listed[k["unused"]]) and os.path.exists(src["unused"]),
                 f"answered, the copy goes and its camera original stays ({ms:.0f} ms)")
        until(lambda: k["unused"] not in [p.table.topLevelItem(i).data(0, 256) for i in range(p.table.topLevelItemCount())], 5)
        names = [p.table.topLevelItem(i).data(0, 256) for i in range(p.table.topLevelItemCount())]
        c.expect(k["unused"] not in names, "the tab no longer lists it")
        choose("cam")
        why = refused("media.trash")
        c.expect(why and "cam is cut into the sequence A cut (in no bin), in the project shell deletes A" in why, f"one cut in is refused, naming its clip and saying where ({why})")
        choose("inplace")
        why = refused("media.trash")
        c.expect(why and "original" in why and os.path.exists(src["inplace"]), f"the original in place is refused ({why})")
        choose("binned")
        asked = []
        orig_ask = sh.ask

        def ask(text, choices):
            asked.append(text)
            return orig_ask(text, choices)
        sh.ask = ask
        sh.answers = [None]
        run("media.trash")
        sh.ask = orig_ask
        c.expect(asked and "binned: the bin A bin (shell deletes A)" in asked[0] and "offline" in asked[0] and os.path.exists(listed[k["binned"]]),
                 f"one in a bin asks, naming its clip and the bin; put away, it stays ({asked[:1]})")

        print("== a file put in the library's folder by hand")
        dropped = os.path.join(library, "media", "dropped by hand.mov")
        shutil.copy(src["inplace"], dropped)
        run("project_media.read_again")
        until(lambda: p.strays_bar.isVisible() and p.outside_bar.isVisible(), 10)
        for n in kept:
            setattr(own, n, kept[n])
        c.expect(p.strays_bar.isVisible() and p.strays_bar.text.text().startswith("1 file "),
                 f"the tab says a file was put there by hand ({p.strays_bar.text.text()!r})")
        c.expect(not waited, f"the files and what it found asked on threads of their own, the shell never waiting ({waited})")
        # What the library uses where it is, outside its folder: said on the tab, with
        # bringing it in offered (asked first; not gone through with here, as the
        # original in place is what the deletes below leave alone).
        bar = p.outside_bar
        c.expect(bar.isVisible() and bar.text.text().startswith("1 file of this library is used where it is") and os.path.dirname(src["inplace"]) in bar.text.text()
                 and bar.buttons[0].text().startswith("Bring into the library"),
                 f"the tab says one file is used where it is, naming its folder, and offers Bring into the library ({bar.text.text()!r})")
        asked = []
        sh.ask = ask
        sh.answers = [None]
        brought = run("media.bring_in")
        sh.ask = orig_ask
        c.expect(brought is None and asked and asked[0].startswith("Copy 1 file into this library as it is?") and "originals are left where they are" in asked[0],
                 f"Bring into the library… asks first, saying what it does ({asked[:1]})")
        sh.answers = ["take"]
        took = run("media.take_in")
        settle(0.8)
        until(lambda: not p.strays_bar.isVisible(), 8)  # the line goes once the tab looks again
        c.expect(took and took["files"][0]["job"] is not None and not p.strays_bar.isVisible(),
                 f"Take them in… asks, ingests it where it is, and the line goes ({took})")

        print("== Delete with media")
        tctx = None
        e.close_project()
        settle(0.5)
        d = D.DeleteDialog(sh.windows[0], e.trash_project(a_path, with_media=True, dry_run=True))
        c.expect(not d.ok.isEnabled(), "Move all to Trash waits for the name")
        d.name.setText("shell deletes")
        c.expect(not d.ok.isEnabled(), "a wrong one won't do")
        d.name.setText("shell deletes A")
        c.expect(d.ok.isEnabled(), "the right one will")
        c.expect(list(d.ticks) == [k["shared"]] and not d.ticks[k["shared"]].isChecked() and "shell deletes B" in d.ticks[k["shared"]].text(),
                 f"the file B uses is offered unticked, naming B ({[t.text() for t in d.ticks.values()]})")
        c.expect(d.keep_renders.isChecked() and not d.keep_renders.isHidden(), f"Keep the rendered files, ticked ({d.keep_renders.text()})")
        c.expect(d.values() == ("shell deletes A", [], False), f"what it sends ({d.values()})")
        orig_exec = D.DeleteDialog.exec

        def answer(dialog):
            dialog.name.setText("shell deletes A")
            return True
        D.DeleteDialog.exec = answer
        try:
            done = run("project.trash_with_media", path=a_path)
        finally:
            D.DeleteDialog.exec = orig_exec
        manifest = done.get("manifest")
        moved = json.load(open(manifest, encoding="utf-8"))["moved"] if manifest and os.path.exists(manifest) else []
        trashed.extend([m["now"] for m in moved] + [manifest])
        c.expect(not os.path.exists(a_path) and not os.path.exists(listed[k["cam"]]) and os.path.exists(src["cam"]),
                 "done, the project and its copies go; camera originals stay")
        c.expect(os.path.exists(src["inplace"]) and os.path.exists(listed[k["shared"]]) and os.path.exists(j.path),
                 "the original in place, B's file and the render stay")
    finally:
        for sh in shells:
            sh.quit()
        for k_, v in saved.items():
            e.set_preference(k_, v)
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        for t in trashed:
            if not t:
                continue
            info = os.path.join(os.path.dirname(os.path.dirname(t)), "info", os.path.basename(t) + ".trashinfo")
            for x in (t, info):
                if os.path.isdir(x):
                    shutil.rmtree(x, ignore_errors=True)
                elif os.path.exists(x):
                    os.remove(x)
        e.clear_rendered()
        e.set_output(folder=was[0], takeover=was[1])
        shutil.rmtree(library, ignore_errors=True)
    print(f"M7c deletes shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
