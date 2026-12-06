"""M7c, part 1: projects from the interface.

    .venv/bin/python python/m7c_projects_check.py --dir /tmp/m7c

A project folder in --dir; the shell in this process. New makes and opens a project;
save now leaves the file whole with no log; save as carries on in the copy, the
original kept; duplicate makes a closed copy beside it; renaming the open project
keeps it open with its bins; close shows the Projects and libraries window; Enter there opens the
one chosen and the bins of the one before are closed; a closed project goes to the
desktop Trash (with its info file saying where it was) and the open one is refused;
and at start, with no project open, the shell opens the last one or shows the
Projects and libraries window, as "shell.startup" says. Every step through the actions, as a key or
script runs them; the dialogs are not opened.
"""

import argparse
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import empty_trashed, recycle_bin_items, trash_now, trashed_said  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, monitors  # noqa: E402

FOLDER = "m7c-check"


def trash_dir(near):
    """Where the engine's Trash puts `near` (the freedesktop rules, as crates/engine/src/trash.rs):
    the home Trash for the home folder's drive (the engine says where, GetFolders), else that
    drive's .Trash/<uid> or .Trash-<uid>."""
    home_trash = Engine().folders()["trash"]
    home = next(d for d in (home_trash, os.path.dirname(home_trash), os.path.expanduser("~")) if os.path.exists(d))
    near = os.path.realpath(near)
    if os.stat(near).st_dev == os.stat(home).st_dev:
        return home_trash
    top = near
    while not os.path.ismount(top):
        top = os.path.dirname(top)
    shared = os.path.join(top, ".Trash", str(os.getuid()))
    return shared if os.path.isdir(shared) else os.path.join(top, f".Trash-{os.getuid()}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtTest, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import projects as P
    from editbrain_shell import projects_window as PW
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    folder = os.path.join(a.dir, "projects")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    trashed = []
    recycled = []  # Windows: the Recycle Bin records this check made
    in_finder = {}  # macOS: what this check put in Finder's Trash, where the engine said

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

    shells = []

    def run(sh, act, **args):
        t0 = time.perf_counter()
        A.ACTIONS[act].fn(A.Context(sh, sh.focused_panel()), **args)
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.15)
        return ms

    def listed(sh):
        """The Projects and libraries window's project rows, read again: {path: row}."""
        w = getattr(sh, "projects_window", None)
        if w is None:
            w = PW.open_window(sh)
        else:
            w.read()
        until(lambda: not w.reading)  # asked on a thread: its answer in
        return {it.data(0, PW.PATH): it for it in w.rows()}

    def entries(w, path):
        """A project's right-click in the window: {text: (enabled, tooltip)}."""
        seen = []
        real = QtWidgets.QMenu

        class Seen(real):
            def exec(self, *_):
                seen.append(self)
        it = w.choose(path)
        QtWidgets.QMenu = Seen
        try:
            w.row_menu(w.tree.visualItemRect(it).center())
        finally:
            QtWidgets.QMenu = real
        return {q.text().split("\t")[0]: (q.isEnabled(), q.toolTip()) for q in seen[-1].actions() if q.text()} if seen else {}

    def path(name):
        return os.path.join(folder, name + ".ebp")

    try:
        e.close_project()
        e.set_project_folder(FOLDER, folder)
        e.set_preference(P.STARTUP, "projects")
        e.set_preference("shell.layout", L.default())
        print("== with no project open at start, startup 'projects'")
        sh = Shell(e)
        shells.append(sh)
        settle(1.0)
        pw = getattr(sh, "projects_window", None)
        c.expect(pw is not None and pw.isVisible() and not e.project().get("open") and sh.windows[0].windowTitle() == "editbrain",
                 f"the Projects and libraries window shows, nothing open ({pw is not None and pw.isVisible()}, {sh.windows[0].windowTitle()!r})")
        if pw is not None:
            pw.close()

        print("== new, save now, save as, duplicate, rename")
        sh.answers.append("services")  # a new project asks which AI it allows
        ms = run(sh, "project.new", name="Alpha", folder=FOLDER)
        c.expect(e.project().get("path") == path("Alpha") and os.path.isfile(path("Alpha")), f"New makes and opens a project in the folder ({ms:.0f} ms)")
        c.expect(sh.windows[0].windowTitle() == "Alpha — editbrain" and not (getattr(sh, "projects_window", None) and sh.projects_window.isVisible()), f"the window says which, the Edit page shown ({sh.windows[0].windowTitle()!r})")
        run(sh, "project.open")
        c.expect(sh.projects_window.isVisible() and e.project().get("path") == path("Alpha"), "Open project given none shows the Projects and libraries window, the project still open")
        sh.projects_window.close()
        settle(0.1)
        seq = e.add_sequence("scene 1")
        e.add_track(seq, "video", "V1")
        bins = sh.widgets["bins"].instance
        b = bins.new_bin()
        bins.open_bin(b)
        settle(0.3)
        ms = run(sh, "project.save")
        wal = path("Alpha") + "-wal"
        c.expect(not os.path.exists(wal) or os.path.getsize(wal) == 0, f"Save now leaves no log: the file alone holds it ({ms:.0f} ms)")
        row = next(p for p in e.projects()["projects"] if p["path"] == path("Alpha"))
        held = {k: row["summary"].get(k) for k in ("sequences", "clips", "bins")}
        c.expect(held == {"sequences": 1, "clips": 0, "bins": 1} and row["folder"] == FOLDER, f"the list says what it holds ({held})")
        print("== project folders: never a project's own Bins folder; always a way to another")
        bins_dir = os.path.splitext(path("Alpha"))[0] + " Bins"
        refused = []
        for bad in (bins_dir, os.path.join(bins_dir, "inside")):
            os.makedirs(bad, exist_ok=True)
            try:
                e.set_project_folder("alpha-bins", bad)
                refused.append("")
                e.set_project_folder("alpha-bins", "")
            except Exception as ex:  # noqa: BLE001
                refused.append(str(ex))
        os.rmdir(os.path.join(bins_dir, "inside"))
        c.expect(all("the bins folder of Alpha" in r for r in refused) and "alpha-bins" not in e.projects()["folders"],
                 f"a project's Bins folder, or a folder inside it, is refused as a project folder, saying whose it is ({refused[0][:90]})")
        from editbrain_shell import choosers as CH_
        from editbrain_shell import projects as PJ
        other = os.path.join(a.dir, "another place")
        os.makedirs(other, exist_ok=True)
        real_item, real_folder = QtWidgets.QInputDialog.getItem, CH_.folder
        offered = []
        try:
            QtWidgets.QInputDialog.getItem = staticmethod(lambda _w, _t, _l, items, _i, _e: (offered.append(list(items)) or (PJ.ANOTHER, True)))
            CH_.folder = lambda *_a, **_k: other
            got = PJ.ask_folder(A.Context(sh, sh.focused_panel()), "New project")
        finally:
            QtWidgets.QInputDialog.getItem, CH_.folder = real_item, real_folder
        fs = e.projects()["folders"]
        c.expect(offered and offered[0][-1] == PJ.ANOTHER and got == other and other in fs.values(),
                 f"New project's folder question ends with Another folder…: chosen, it is made a project folder and used ({offered[:1]}, {got})")
        e.set_project_folder(next(n for n, p_ in fs.items() if p_ == other), "")
        ms = run(sh, "project.save_as", name="Beta")
        c.expect(e.project().get("path") == path("Beta") and os.path.isfile(path("Alpha")), f"Save as carries on in the copy, the original kept ({ms:.0f} ms)")
        c.expect(any(s["name"] == "scene 1" for s in e.project()["sequences"].values()) if isinstance(e.project()["sequences"], dict) else
                 any(s["name"] == "scene 1" for s in e.project()["sequences"]), "the copy holds what the original did")
        e.add_sequence("only in Beta")
        e.save_project()
        alpha = next(p for p in e.projects()["projects"] if p["path"] == path("Alpha"))
        c.expect(alpha["summary"]["sequences"] == 1, f"and an edit after it goes to the copy alone (Alpha has {alpha['summary']['sequences']})")
        print("== a project whose media is not in its library says so")
        listed(sh)
        pw = sh.projects_window
        # What a project uses where it lies is the engine's (GetProjectsAndLibraries): shown
        # as it says, here from an answer of its own.
        kept = pw.data
        pw.data = {**kept, "projects": [dict(p, outside=[{"place": "/media/FS_MEDIA3", "files": 2100}, {"place": "/media/FS_MEDIA1", "files": 30}])
                                        if p["path"] == path("Alpha") else dict(p, outside=[]) for p in kept["projects"]]}
        pw.fill()
        row = pw.choose(path("Alpha"))
        details = [row.child(i).text(0) for i in range(row.childCount())] if row is not None else []
        c.expect("Uses where it lies: FS_MEDIA3 · 2,100 files, FS_MEDIA1 · 30 files" in details,
                 f"opened out, a project says the files it uses where they lie, and where ({details})")
        c.expect(entries(pw, path("Alpha")).get("Bring into its library the files it uses where they lie…", (False,))[0] is False,
                 "its Bring into its library… grayed while it is not the open project")
        pw.data = kept
        pw.fill()
        row = pw.choose(path("Alpha"))
        c.expect(not any(row.child(i).text(0).startswith("Uses where it lies") for i in range(row.childCount())), "and nothing said once its media is all in its library")
        pw.close()

        print("== Copy project and media, and without")
        from editbrain_shell import project_copy as PCY
        out_dir = os.path.join(a.dir, "copied out")
        shutil.rmtree(out_dir, ignore_errors=True)
        os.makedirs(os.path.join(out_dir, "travel"))
        os.makedirs(os.path.join(out_dir, "replace"))
        ctx_ = A.Context(sh, sh.focused_panel())
        box = PCY.CopyBox(ctx_, True)
        c.expect(not box.copy_button.isEnabled() and "Choose the folder" in box.said.text() and box.kind.value() == "travel",
                 f"the window asks where, a travel project unless said; nothing to copy until it knows ({box.said.text()})")
        box.to.setText(os.path.join(out_dir, "travel"))
        c.expect(box.copy_button.isEnabled() and "free there" in box.said.text() and "comes back" in box.kind_said.text(),
                 f"a folder given: what it takes and the room there, said before anything is copied ({box.said.text()[:90]})")
        if os.environ.get("EDITBRAIN_CHECK_SHOT"):  # a picture of the window, to look at
            box.show()
            settle(1.5)
            box.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "copy_project.png"))
            box.hide()
        c.expect(box.takes.value() == "all" and not box.handles.isEnabled() and box.settings()["used"] is False, "all its media unless said; handles only with what is used")
        box.takes.set_value("used")
        box.look()
        c.expect(box.handles.isEnabled() and box.settings() == {"to": os.path.join(out_dir, "travel"), "kind": "travel", "used": True, "handles": PCY.HANDLES, "renders": False}
                 and "used nearly whole" not in box.said.text(), f"only what the sequences use: handles asked; a project with no media is told nothing of pieces ({box.said.text()[-80:]})")
        c.expect("Of 3 clips only the part used goes, with 12 frames more each side" in PCY.used_text({"pieces": 3, "left_out": 1}, 12)
                 and "1 clip no sequence uses is left out" in PCY.used_text({"pieces": 3, "left_out": 1}, 12) and "all of it goes" in PCY.used_text({}, 12), "what a used-only copy leaves is said in words")
        if os.environ.get("EDITBRAIN_CHECK_SHOT"):
            box.show()
            settle(1.5)
            box.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "copy_project_used.png"))
            box.hide()
        box.renders.setChecked(True)
        c.expect(box.renders.isEnabled() and box.settings()["renders"] is True, "a travel copy's renders go only when asked")
        box.takes.set_value("all")
        box.kind.set_value("replacement")
        box.look()
        c.expect(not box.renders.isEnabled() and box.settings()["renders"] is False, "a replacement takes them anyway: nothing to ask")
        c.expect("for good" in box.kind_said.text(), "a replacement says the project moves there for good")
        box.to.setText(os.path.dirname(path("Beta")))
        c.expect(not box.copy_button.isEnabled() and "can't be copied there" in box.said.text(), f"into its own folder: refused, said why ({box.said.text()[:80]})")
        box.reject()
        box.deleteLater()
        # Its Choose…: the chooser goes inside this small window, which grows to hold it.
        from editbrain_shell import choosers as CH
        box = PCY.CopyBox(ctx_, False)
        box.show()
        until(lambda: box.height() < CH.ROOM[1], 3)  # (shown, and fitted to what it holds)
        was, saw = (box.width(), box.height()), {}

        def pick():
            ch = next((x for x in box.findChildren(CH.Chooser) if x.isVisible()), None)
            if ch is None:
                QtCore.QTimer.singleShot(20, pick)
                return
            QtWidgets.QApplication.processEvents()
            saw["chooser"], saw["box"] = (ch.width(), ch.height()), (box.width(), box.height())
            saw["under"] = box.copy_button.isVisible() or box.said.isVisible()
            if os.environ.get("EDITBRAIN_CHECK_SHOT"):
                box.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "copy_project_choose.png"))
            ch.selectFile(os.path.join(out_dir, "travel"))
            ch.accept()
        QtCore.QTimer.singleShot(50, pick)
        box.choose()
        settle(0.3)
        c.expect(was[0] < CH.ROOM[0] and was[1] < CH.ROOM[1] and saw.get("chooser") == CH.ROOM and saw.get("box") == CH.ROOM and saw.get("under") is False,
                 f"Choose… in the copy window: the window ({was}) grows and the chooser covers it whole ({saw.get('chooser')} in {saw.get('box')})")
        c.expect(box.to.text() == os.path.join(out_dir, "travel") and box.width() < CH.ROOM[0] and box.height() < CH.ROOM[1] and box.copy_button.isEnabled() and box.copy_button.isVisible() and box.said.isVisible(),
                 f"and with the folder chosen it is its own size again ({(box.width(), box.height())}), the copy ready")
        box.reject()
        box.deleteLater()
        got = A.ACTIONS["project.copy_without_media"].fn(ctx_, to=os.path.join(out_dir, "travel"), kind="travel")
        settle(0.2)
        there = os.path.join(out_dir, "travel", os.path.basename(path("Beta")))
        c.expect(got and got["job"] == 0 and os.path.isfile(there), f"Copy project without media: the project alone is there ({sorted(os.listdir(os.path.join(out_dir, 'travel')))})")
        got = A.ACTIONS["project.copy_with_media"].fn(ctx_, to=os.path.join(out_dir, "replace"), kind="replacement")
        until(lambda: not any(x["state"] == "copying" for x in e.project_copies()), 20)
        c.expect(got and os.path.isfile(os.path.join(out_dir, "replace", os.path.basename(path("Beta")))) and e.project().get("path") == path("Beta"),
                 "Copy project and media: copied, the open project still the one open")
        print("== Copy project: a travel copy there already is brought up to date")
        box = PCY.CopyBox(ctx_, False, os.path.join(out_dir, "travel"))
        until(lambda: (box.look(), not (box.plan or {}).get("reading"))[1], 20)
        c.expect(box.copy_button.text() == "Update the copy" and box.copy_button.isEnabled() and "holds a travel copy of this project, made " in box.said.text()
                 and "go to the trash" in box.said.text() and "No media is copied" in box.said.text(),
                 f"the folder holds a travel copy of this project: updating it is offered, saying what happens to the one there ({box.said.text()[:110]})")
        box.kind.set_value("replacement")
        box.look()
        c.expect(box.copy_button.text() == "Copy" and not box.copy_button.isEnabled() and "already exists" in box.said.text(), f"as a replacement it is in the way, as before ({box.said.text()[:80]})")
        box.reject()
        box.deleteLater()
        box = PCY.CopyBox(ctx_, True)
        box.to.setText(os.path.join(out_dir, "replace"))
        up = {"at": "2026-11-12 09:30 EST", "by": "edit1 (me)", "trip": 1}
        box.plan = {"update": up, "refused": [], "reading": False, "files": 3692, "bytes": 900_000_000_000, "there_files": 3480, "there_bytes": 859_000_000_000, "free": 1_100_000_000_000,
                    "missing": 0, "parts": [], "sample": None}
        box.show_plan()
        said = box.said.text()
        c.expect(box.copy_button.text() == "Update the copy" and box.copy_button.isEnabled()
                 and all(t in said for t in ("made 2026-11-12 09:30 EST by edit1 (me)", "212 files new or changed since, 41.0 GB, are copied", "3,480 files already there are kept as they are", "nothing on the drive is removed")),
                 f"with media: what is new is copied, what is there kept, each said with its size ({said[:140]})")
        if os.environ.get("EDITBRAIN_CHECK_SHOT"):
            box.show()
            settle(1.5)
            box.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "copy_project_update.png"))
            box.hide()
        box.plan = dict(box.plan, refused=["the travel copy there has work that was not brought back (2 sequences changed, 14 clips made): bring it back first (Bring project back…)"])
        box.show_plan()
        c.expect(not box.copy_button.isEnabled() and "It can't be brought up to date: the travel copy there has work that was not brought back (2 sequences changed, 14 clips made)" in box.said.text(),
                 f"work in it not brought back: refused, saying what there is and to bring it back first ({box.said.text()[-110:]})")
        box.plan = dict(box.plan, reading=True)
        box.show_plan()
        c.expect(not box.copy_button.isEnabled() and "Reading the travel copy that is there" in box.said.text(), "while the copy there is read, it says so")
        box.plan = None
        box.reject()
        box.deleteLater()
        up_in_trash = trash_now(out_dir, trash_dir)  # (on Windows the Recycle Bin)
        told = []
        real_say = sh.say
        sh.say = lambda text, *a_, **k_: (told.append(text), real_say(text, *a_, **k_))[1]
        try:
            got = A.ACTIONS["project.copy_without_media"].fn(ctx_, to=os.path.join(out_dir, "travel"), kind="travel")
        finally:
            sh.say = real_say
        # macOS: where the engine said each went (Finder's Trash can't be listed).
        up_new = trashed_said((got or {}).get("trashed")) if sys.platform == "darwin" else {i: n for i, n in trash_now(out_dir, trash_dir).items() if i not in up_in_trash}
        up_trashed = sorted(up_new.values())
        c.expect(got and got.get("update") and os.path.isfile(there) and any(n.startswith(os.path.basename(there)) for n in up_trashed) and told and "brought up to date" in told[-1],
                 f"Copy project to it again: the copy is brought up to date, the project that was there in the trash, and it is said ({up_trashed}; {told[-1:]})")
        empty_trashed(up_new)  # nothing left behind
        print("== Bring project back")
        back = PCY.BackBox(ctx_)
        c.expect(not back.bring.isEnabled() and "Choose the travel copy" in back.said.text(), f"the window asks which copy ({back.said.text()})")
        back.path.setText(there)
        back.look()
        until(lambda: (back.show_read(), (back.read or {}).get("state") != "reading")[1], 20)
        c.expect((back.read or {}).get("state") == "read" and "Nothing was made or changed" in back.said.text() and not back.bring.isEnabled(),
                 f"a travel copy nothing was done in: read, and nothing to bring ({back.said.text()[:70]})")
        back.path.setText(os.path.join(out_dir, "replace", os.path.basename(path("Beta"))))
        back.look()
        c.expect("can't be brought back" in back.said.text() and "travel project" in back.said.text() and not back.bring.isEnabled(),
                 f"a replacement: refused, said why ({back.said.text()[:90]})")
        said = PCY.back_text({"report": {"versions": [{"name": "Reel 1 v2", "of": "Reel 1"}], "sequences": ["Pickups"], "bins": ["Day 9"], "clips": 12, "changed": 3,
                                         "both": [{"name": "14B-3", "what": "name"}], "marks": 2, "moved": 4, "left": 0, "marked": 3, "nothing": False},
                              "media": [{"part": "x", "folder": "/media/T7/MyFilm_x_edit2"}]})
        c.expect(all(t in said for t in ("1 sequence changed away", "“Reel 1 v2”", "1 sequence, 1 bin, 12 clips", "3 clips and bins renamed", "1 of those was changed here too",
                                         "4 things moved between bins", "2 markers on clips", "/media/T7/MyFilm_x_edit2", "Nothing here is removed or replaced")),
                 f"what would come is said in words ({said[:120]})")
        only = PCY.back_text({"report": {"clips": 1, "nothing": False}, "media": [{"part": "x", "folder": "/media/T7/MyFilm_x_edit2", "files": 0, "renders": 1_200_000_000}]})
        both = [{"part": "x", "folder": "/media/T7/MyFilm_x_edit2", "files": 40, "renders": 1_200_000_000}]
        c.expect("Timeline renders made away (1.2 GB) are in /media/T7/MyFilm_x_edit2, and play from there" in only
                 and "Media ingested away and timeline renders made away (1.2 GB) are in" in PCY.back_text({"report": {"clips": 1, "nothing": False}, "media": both})
                 and "Media ingested away is in /media/T7/MyFilm_x_edit2, and plays from there" in said,
                 f"renders made away are said, alone or with media ingested away ({only[:90]})")
        c.expect(PCY.move_label([{"files": 0, "renders": 5}]) == "Move the renders made away home too" and PCY.move_label(both) == "Move the media and renders made away home too"
                 and PCY.move_label([{"part": "x"}]) == "Move the media ingested away home too", "and the move is named for what it takes")
        if os.environ.get("EDITBRAIN_CHECK_SHOT"):  # a picture of the window, to look at
            back.said.setText(said)
            PCY.C.tone(back.said, sh.theme, "text")
            back.bring.setEnabled(True)
            back.adjustSize()
            back.show()
            settle(1.5)
            back.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "bring_back.png"))
            back.hide()
        print("== Bring project back: media ingested away, moved home")
        real = PCY.home_choices, PCY.move_plan
        asked = []
        room = {"Fast": {"bytes": 38_000_000_000, "files": 412, "free": 1_200_000_000_000, "seconds": 253, "refused": []},
                "Small": {"bytes": 38_000_000_000, "files": 412, "free": 9_000_000_000, "seconds": 253, "refused": ["Small has 9.0 GB free, 38.0 GB needed"]}}
        PCY.home_choices = lambda _e: ["Fast", "Small"]
        PCY.move_plan = lambda _e, parts, to: (asked.append((list(parts), to)), room[to])[1]
        try:
            c.expect(not back.media.isVisibleTo(back) and back.move_to() is None, "a copy with no media ingested away: no move is offered")
            read = {"state": "read", "report": {"clips": 12, "nothing": False}, "media": [{"part": "x", "folder": "/media/T7/MyFilm_x_edit2"}, {"part": "y", "folder": None}]}
            back.show()
            back.offer(read)
            settle(0.1)
            c.expect(back.media.isVisibleTo(back) and back.move.isChecked() and [back.where.itemText(i) for i in range(back.where.count())] == ["Fast", "Small"]
                     and back.move_to() == "Fast" and asked[-1] == (["x"], "Fast"),
                     f"media ingested away, its drive connected: the move home is offered, on, to where ingest would put media now; a part not connected is left out ({asked[-1:]})")
            c.expect(all(t in back.move_said.text() for t in ("38.0 GB", "412 files", "1.2 TB free there", "about 4 minutes", "left there")),
                     f"what it takes and the room there are said before anything moves ({back.move_said.text()})")
            if os.environ.get("EDITBRAIN_CHECK_SHOT"):  # a picture of the window, to look at
                back.said.setText(said)
                PCY.C.tone(back.said, sh.theme, "text")
                back.bring.setEnabled(True)
                back.adjustSize()
                settle(1.5)
                back.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "bring_back_media.png"))
            back.where.setCurrentIndex(1)
            c.expect(not back.move.isChecked() and back.move_to() is None and "can't be moved there" in back.move_said.text() and "9.0 GB free" in back.move_said.text()
                     and back.where.isEnabled(),
                     f"a place without the room: said why, and the move is off ({back.move_said.text()})")
            if os.environ.get("EDITBRAIN_CHECK_SHOT"):
                back.adjustSize()
                settle(1.0)
                back.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], "bring_back_media_refused.png"))
            back.where.setCurrentIndex(0)
            c.expect(back.move.isChecked() and back.move_to() == "Fast", "another place chosen: asked for again, and on")
            back.move.setChecked(False)
            c.expect(back.move_to() is None and not back.where.isEnabled() and "stays on the travel drive" in back.move_said.text(),
                     f"switched off: it stays on the travel drive, said ({back.move_said.text()})")
            back.offer(None)
            c.expect(not back.media.isVisibleTo(back) and back.move_to() is None, "another copy read with none: the offer goes")
            back.hide()
        finally:
            PCY.home_choices, PCY.move_plan = real

        class Moves:  # an engine's moves home, as the activity indicator reads them
            def __init__(self):
                self.home = None
            def moves(self):
                return {"moves": [], "left": [], "home": self.home}
        class FakeShell:
            def __init__(self):
                self.engine, self.told, self.media_home = Moves(), [], None
            def say(self, text):
                self.told.append(text)
        fs = FakeShell()
        c.expect(PCY.moving_home(fs) is None, "nothing moving home: the activity indicator says nothing of it")
        fs.media_home = {"to": "Fast", "said": False}
        fs.engine.home = {"to": "Fast", "state": "moving", "moves": [{"part": "x", "job": 1, "from": "/t", "waiting": False}], "bytes": 1000, "bytes_done": 250, "done": 0, "notes": []}
        got = PCY.moving_home(fs)
        c.expect(got and got[0] == "Media home: 25%" and got[2] is None, f"moving: how far it is ({got})")
        fs.engine.home.update(state="waiting")
        got = PCY.moving_home(fs)
        c.expect(got and "waiting for the drive" in got[0] and got[2] is None and not fs.told,
                 f"its drive unplugged: it waits for the drive, and is not called failed ({got})")
        fs.engine.home.update(state="done", done=1)
        got = PCY.moving_home(fs)
        c.expect(got is None and fs.media_home is None and len(fs.told) == 1 and "is home on Fast" in fs.told[0], f"done: said once, and no more ({fs.told})")
        fs.media_home = {"to": "Fast", "said": False}
        fs.engine.home = {"to": "Fast", "state": "failed", "moves": [{"part": "x", "job": 3, "from": "/t", "waiting": False}], "bytes": 1000, "bytes_done": 0, "done": 0, "notes": ["a file read back differs"]}
        got = PCY.moving_home(fs), PCY.moving_home(fs)
        c.expect(got[1] and got[1][2] == "home:3" and len(fs.told) == 2 and "a file read back differs" in fs.told[1] and "Media tool" in fs.told[1],
                 f"a move that failed with its drive there: said once why, and where to move it from ({fs.told[1:]})")
        print("== Bring project back: renders made away beside the travel project")
        rb = {"folder": "/media/T7/MyFilm Renders", "to": "/home/me/MyFilm Renders", "files": 31, "bytes": 2_400_000_000}
        back.read = {"state": "read", "report": {"clips": 3, "nothing": False}, "renders_beside": rb}
        back.show_read()
        c.expect(back.beside.isVisibleTo(back) and back.renders.isChecked() and back.renders_home() and back.bring.isEnabled()
                 and all(t in back.renders_said.text() for t in ("2.4 GB", "31 files", "/home/me/MyFilm Renders", "left there"))
                 and "Timeline renders made away (2.4 GB) are beside the travel project, in /media/T7/MyFilm Renders" in back.said.text(),
                 f"renders beside the travel project: copying them home is offered, on, with what it takes ({back.renders_said.text()[:80]})")
        back.read = {"state": "read", "report": {"nothing": True}, "renders_beside": rb}
        back.show_read()
        c.expect(back.bring.isEnabled() and "Nothing else was made or changed" in back.said.text() and "One undo" not in back.said.text(),
                 f"nothing else to bring: the renders can still be brought ({back.said.text()[:90]})")
        back.renders.setChecked(False)
        c.expect(not back.bring.isEnabled() and not back.renders_home() and "rendered again here" in back.renders_said.text(),
                 f"turned off with nothing else to bring: nothing to do, and it says what that costs ({back.renders_said.text()[:70]})")
        back.renders.setChecked(True)
        back.read = {"state": "read", "report": {"nothing": True}}
        back.show_read()
        c.expect(not back.beside.isVisibleTo(back) and not back.bring.isEnabled() and not back.renders_home(), "a copy with no renders beside it: nothing is offered")
        class Copies:
            def __init__(self):
                self.jobs = [{"job": 7, "state": "copying", "bytes": 1000, "bytes_done": 400, "note": ""}]
            def project_copies(self):
                return self.jobs
        fs = FakeShell()
        fs.engine, fs.renders_home = Copies(), None
        c.expect(PCY.renders_coming(fs) is None, "no renders coming home: the activity indicator says nothing of it")
        fs.renders_home = {"job": 7, "to": "/home/me/MyFilm Renders", "said": False}
        got = PCY.renders_coming(fs)
        c.expect(got and got[0] == "Renders home: 40%" and got[2] is None, f"coming: how far it is ({got})")
        fs.engine.jobs[0].update(state="failed", note="a file read back differs")
        got = PCY.renders_coming(fs), PCY.renders_coming(fs)
        c.expect(got[1] and got[1][2] == "renders:7" and len(fs.told) == 1 and "a file read back differs" in fs.told[0], f"failed: said once why ({fs.told})")
        fs.engine.jobs[0].update(state="done", note="")
        got = PCY.renders_coming(fs)
        c.expect(got is None and fs.renders_home is None and len(fs.told) == 2 and "are home in /home/me/MyFilm Renders" in fs.told[1], f"done: said once, and no more ({fs.told[1:]})")
        back.reject()
        back.deleteLater()
        tree_panel = sh.widgets["bins"].instance
        a_bin = next((o for o in e.objects(kinds="editbrain.bin")), None)
        if a_bin:
            e.set_property(a_bin["id"], "editbrain.came_back", {"at": "then", "from": "T7"})
            until(lambda: "brought back" in tree_panel.items[a_bin["id"]].toolTip(0) if a_bin["id"] in tree_panel.items else False, 5)
            tip = tree_panel.items[a_bin["id"]].toolTip(0)
            c.expect("Something was brought back into this bin" in tip and "T7" in tip, f"a bin something came back into says so in the bin list ({tip})")
            run(sh, "bins.clear_came_back")
            until(lambda: not e.object(a_bin["id"])["props"].get("editbrain.came_back"), 5)
            c.expect(not e.object(a_bin["id"])["props"].get("editbrain.came_back") and e.project()["undo"] == "clear brought-back marks", "Clear the brought-back marks takes the mark off, one undo step")
            e.undo()
            e.undo()
        listed(sh)
        got = entries(pw, path("Alpha"))
        c.expect(got.get("Copy with media…", (True,))[0] is False and got.get("Copy without media…", (True,))[0] is False,
                 f"a project that is not the open one: its copies grayed in its right-click ({ {k: v for k, v in got.items() if k.startswith('Copy')} })")
        got = entries(pw, path("Beta"))
        c.expect(all(got.get(k, (False,))[0] for k in ("Copy with media…", "Copy without media…", "Bring back…")),
                 f"the open one: both offered, and Bring back… ({ {k: v[0] for k, v in got.items()} })")
        pw.close()
        shutil.rmtree(out_dir, ignore_errors=True)
        ms = run(sh, "project.duplicate", path=path("Alpha"), name="Alpha copy")
        c.expect(os.path.isfile(path("Alpha copy")) and e.project().get("path") == path("Beta"), f"Duplicate makes a closed copy beside it ({ms:.0f} ms)")
        until(lambda: path("Alpha copy") in listed(sh))
        c.expect(set(listed(sh)) >= {path("Alpha"), path("Beta"), path("Alpha copy")}, f"the Projects window lists all three ({len(listed(sh))})")
        open_bins = [pid for pid in sh.widgets if pid.startswith("bin-")]
        ms = run(sh, "project.rename", path=path("Beta"), name="Beta 2")
        c.expect(e.project().get("path") == path("Beta 2") and not os.path.exists(path("Beta")) and sh.windows[0].windowTitle() == "Beta 2 — editbrain",
                 f"renaming the open project keeps it open ({ms:.0f} ms, {sh.windows[0].windowTitle()!r})")
        c.expect(open_bins and all(pid in sh.widgets for pid in open_bins), f"with its bins open ({open_bins})")

        print("== close, open from the window, the Trash")
        ms = run(sh, "project.close")
        pj = sh.projects_window
        c.expect(not e.project().get("open") and pj.isVisible() and sh.windows[0].windowTitle() == "editbrain" and ms < 80,
                 f"Close shows the Projects and libraries window, nothing open ({ms:.0f} ms, under 80)")
        until(lambda: not pj.reading)
        pj.choose(path("Alpha"))
        pj.activateWindow()
        until(pj.isActiveWindow)
        pj.tree.setFocus()
        settle(0.1)
        t0 = time.perf_counter()
        QtTest.QTest.keyClick(pj.tree, QtCore.Qt.Key.Key_Return)
        ok = until(lambda: e.project().get("path") == path("Alpha"))
        c.expect(ok is not None and not pj.isVisible(), f"Enter on a project in the window opens it, and the window closes ({(time.perf_counter() - t0) * 1e3:.0f} ms)")
        settle(0.3)
        c.expect(not [pid for pid in sh.widgets if pid.startswith("bin-")], "and the bins of the one before are closed")
        mine = {1: int(sh.widgets["record"].instance.body.picture.winId()), 2: int(sh.widgets["source"].instance.body.picture.winId())}
        if sys.platform == "darwin":
            # macOS: a monitor's viewer names its view to the engine by this process's number
            # above a count (crates/viewer's register_view), not by the view's winId (its
            # NSView): the two monitors' ids are this process's, and not the same.
            mine = None

        def ours_again():
            got = monitors(e)
            if mine is not None:
                return got == mine
            pid = (os.getpid() & 0x7FFF) << 16
            return set(got) == {1, 2} and got[1] != got[2] and all(w and (w & ~0xFFFF) == pid for w in got.values())
        ok = until(ours_again)
        c.expect(ok is not None, f"back on the Edit page both monitors have their windows again ({monitors(e)} want {mine})")
        settle(1.0)  # the monitors' new swapchains made (the screen stalls while they are)
        # The engine's listing is asked on a thread (over half a second with projects on
        # shared storage), so opening the window never waits for it; filling the list from
        # the answer is timed apart.
        spent = {}
        listing, filling = sh.engine.projects_and_libraries, pj.fill

        def timed(name, f):
            def g(*a, **k):
                t = time.perf_counter()
                try:
                    return f(*a, **k)
                finally:
                    spent[name] = spent.get(name, 0.0) + (time.perf_counter() - t) * 1e3
            return g

        sh.engine.projects_and_libraries, pj.fill = timed("listing", listing), timed("filling", filling)
        t0 = time.perf_counter()
        sh.show_projects()
        ms = (time.perf_counter() - t0) * 1e3
        print(f"  (the window shown in {ms:.0f} ms)")
        c.expect("listing" not in spent and pj.reading and pj.isVisible(), "the Projects and libraries window again: the engine's listing asked on a thread of its own, not waited for")
        ok = until(lambda: not pj.reading)
        sh.engine.projects_and_libraries, pj.fill = listing, filling
        c.expect(ok is not None and spent.get("filling", 99) < 20, f"and the list filled from its answer {ok or 0:.0f} ms later (filling it {spent.get('filling', 0):.0f} ms, under 20; {len(pj.data.get('projects', []))} projects)")
        pj.close()
        sh.show_edit()
        ok = until(ours_again)
        c.expect(ok is not None, f"and back, the monitors in their windows ({monitors(e)})")
        try:
            run(sh, "project.trash", path=path("Alpha"), sure=True)
            refused = False
        except Exception as ex:  # noqa: BLE001
            refused = "open" in str(ex)
        c.expect(refused and os.path.isfile(path("Alpha")), "the open project can't be moved to the Trash")
        if os.name == "nt":
            # Windows' Recycle Bin: its records name where each item was.
            before = set(recycle_bin_items(path("Alpha copy")))
            ms = run(sh, "project.trash", path=path("Alpha copy"), sure=True)
            new = {i: was for i, was in recycle_bin_items(path("Alpha copy")).items() if i not in before}
            recycled.extend(new)
            c.expect(not os.path.exists(path("Alpha copy")) and sorted(os.path.normcase(w) for w in new.values()) == sorted(os.path.normcase(p) for p in (path("Alpha copy"), os.path.join(folder, "Alpha copy Bins"))),
                     f"a closed project goes to the Recycle Bin, which knows where it was ({ms:.0f} ms, {sorted(new.values())})")
        elif sys.platform == "darwin":
            # Finder's Trash, which shows it and puts it back: where each went, the engine says.
            t0 = time.perf_counter()
            said = A.ACTIONS["project.trash"].fn(A.Context(sh, sh.focused_panel()), path=path("Alpha copy"), sure=True)
            ms = (time.perf_counter() - t0) * 1e3
            settle(0.15)
            went = trashed_said((said or {}).get("trashed"))
            in_finder.update(went)
            names = sorted(went.values())
            c.expect(not os.path.exists(path("Alpha copy")) and went and all(os.path.lexists(p) and (os.sep + ".Trash") in p for p in went)
                     and any(n.startswith("Alpha copy") and n.endswith(".ebp") for n in names) and any(n.startswith("Alpha copy Bins") for n in names),
                     f"a closed project goes to Finder's Trash, from which it can be put back ({ms:.0f} ms, {names})")
        else:
            bin_ = trash_dir(path("Alpha copy"))  # the check folder may be on another drive (/tmp): its own Trash
            before = set(os.listdir(os.path.join(bin_, "files"))) if os.path.isdir(os.path.join(bin_, "files")) else set()
            ms = run(sh, "project.trash", path=path("Alpha copy"), sure=True)
            new = set(os.listdir(os.path.join(bin_, "files"))) - before if os.path.isdir(os.path.join(bin_, "files")) else set()
            trashed += [(bin_, n) for n in new]
            info = [open(os.path.join(bin_, "info", n + ".trashinfo"), encoding="utf-8").read() for n in new]
            info = "".join(info)
            c.expect(not os.path.exists(path("Alpha copy")) and sorted(re.sub(r"\.\d+$", "", n) for n in new) == ["Alpha copy Bins", "Alpha copy.ebp"] and "Alpha%20copy.ebp" in info and "Alpha%20copy%20Bins" in info,
                     f"a closed project goes to the Trash, its info saying where it was ({ms:.0f} ms, {sorted(new)})")
        until(lambda: path("Alpha copy") not in listed(sh))
        c.expect(path("Alpha copy") not in listed(sh), "and leaves the Projects and libraries window")
        sh.projects_window.close()
        sh.close()
        shells.remove(sh)

        print("== startup 'last'")
        e.close_project()
        e.set_preference(P.STARTUP, "last")
        sh = Shell(e)
        shells.append(sh)
        settle(1.0)
        c.expect(e.project().get("path") == path("Alpha") and sh.windows[0].windowTitle() == "Alpha — editbrain",
                 f"with startup 'last' the last project opened is opened again ({e.project().get('path')})")
        menu = next(m for m in sh.windows[0].menuBar().findChildren(QtWidgets.QMenu) if m.title() == "&File")
        c.expect([q.text().split("\t")[0] for q in menu.actions() if q.text()][:4] == ["Projects and libraries…", "New project…", "Open project", "Open recent"],
                 "the File menu has the project commands")
        keys = {k: v for k, v in sh.keymap["anywhere"].items() if isinstance(v, str) and v.startswith("project.")}
        c.expect(keys == {"ctrl+o": "project.window", "ctrl+n": "project.new", "ctrl+s": "project.save", "ctrl+shift+s": "project.save_as"},
                 f"and their keys ({keys})")

        print("== a narrow Bins group")
        sh.show_bins()
        settle(0.2)
        st = next(iter(sh.stacks()))
        least = st.minimumSizeHint().width()
        c.expect(least < 300, f"the bins can be made as narrow as the Bins panel needs ({least} px)")
        A.ACTIONS["output.window"].fn(A.Context(sh, sh.focused_panel()))
        settle(0.3)
        out = sh.widgets.get("output")
        c.expect(out is not None and isinstance(out.content, QtWidgets.QScrollArea), "a panel of controls (Output) scrolls when squeezed, not crushed")
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        for sh in shells:
            sh.close()
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        e.set_project_folder(FOLDER, "")
        now = e.preferences("shell.")
        for k in set(now) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():  # and those it changed, back as they were
            if now.get(k) != v:
                e.set_preference(k, v)
        for k, v in saved.items():
            e.set_preference(k, v)
        for i in recycled:  # only what this check put there: the record and the item
            item = os.path.join(os.path.dirname(i), "$R" + os.path.basename(i)[2:])
            shutil.rmtree(item, ignore_errors=True) if os.path.isdir(item) else (os.remove(item) if os.path.exists(item) else None)
            if os.path.exists(i):
                os.remove(i)
        empty_trashed(in_finder)  # macOS: only what this check put in Finder's Trash
        for bin_, n in trashed:  # only what this check put there
            f = os.path.join(bin_, "files", n)
            shutil.rmtree(f) if os.path.isdir(f) else os.remove(f)  # a project's Bins folder goes in beside it
            os.remove(os.path.join(bin_, "info", n + ".trashinfo"))
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7c projects check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
