"""M7c, part 2: media across projects, and the Project media tab.

    .venv/bin/python python/m7c_media_check.py --dir /tmp/m7c

Ingest with no library goes into the open project's own, made the first time in the
media location as <location>/<project name> and kept by the project, the library
saying which project it was made for; a second ingest goes into the same one. The
libraries list says where each is, what it holds and for whom. Media use follows a
file through clips and bins to the sequences it is cut into, across projects: the open
one as it is now, a closed one as it was saved. In the shell, the Project media tab
opens beside the bins, its files read on a thread: each named as its clip, when it came
in, its faces, where this project uses it, and (asked) the other projects using it;
Enter makes clips of the chosen in the bin used last, one undo step; dragged onto a
bin's tab, an open bin or a bin in the Bins panel, clips there. Ingesting a file the
library has asks first (use the one there, or ingest it again); a drop on a bin from
outside is given the files its drag carried. Files ingested into a bin bring nothing
over the bins and show at its foot. The jobs pop-up pauses, resumes and cancels ingest
(bringing files in while paused asking whether to resume); a canceled job's row Try
again queues it again. Fast-track ingest (the pop-up's switch, and the action) holds
playback and the timeline: a bar says why, the timeline is grayed, playing is refused
saying so; turned off, all is back.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import outside_folder  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import SOURCE, Check, F  # noqa: E402

FOLDER = "m7c-media-check"
LOCATION = "test-media"
NAME = "m7c media check"
CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.kinds import project_media as PMK
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    folder = os.path.join(a.dir, "projects")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    root = e.status().media_locations[LOCATION]
    made = []  # library folders this check made

    def wait(jobs, secs=300):
        want = {(j["library"], j["job"]) for j in jobs}
        t0 = time.time()
        while time.time() - t0 < secs:
            got = [j for j in e.status().ingest if (j.library, j.job) in want]
            if got and all(j.state in ("done", "rejected", "failed") for j in got):
                return got
            time.sleep(0.2)
        return []

    def path(name):
        return os.path.join(folder, name + ".ebp")

    shells = []
    try:
        e.close_project()
        e.set_project_folder(FOLDER, folder)
        for d in (os.path.join(root, NAME), os.path.join(root, "Other")):
            shutil.rmtree(d, ignore_errors=True)

        print("== ingest into the project's own library")
        e.open_project(path(NAME))
        jobs = e.ingest("", [SOURCE], location=LOCATION)
        lib_dir = jobs[0]["library"]
        made.append(lib_dir)
        lib = jobs[0]["library_id"]
        want = f"{NAME}_{lib[:6]}_{e.status().machine}"
        c.expect(os.path.normpath(lib_dir) == os.path.join(root, want), f"with no library named it is made as <location>/<project name>_<id>_<machine> ({lib_dir})")
        done = wait(jobs)
        c.expect(done and done[0].state == "done", f"and the file goes in ({[j.state for j in done]})")
        key = done[0].key
        c.expect(e.view(1).get(1, {}).get("editbrain.library") == lib, "the project keeps its library")
        again = e.ingest("", [SOURCE])
        c.expect(again[0]["library_id"] == lib, "a second ingest goes into the same library, no location needed")
        wait(again)
        row = next((x for x in e.libraries() if x["id"] == lib), None)
        uid = next(p["summary"]["id"] for p in e.projects()["projects"] if p["path"] == path(NAME))
        c.expect(row and row["online"] and row["location"] == LOCATION and row["media"] == 1 and row["bytes"] > 0,
                 f"the libraries list says where it is and what it holds ({row and {k: row[k] for k in ('location', 'media', 'bytes')}})")
        c.expect(row and row["project"] == {"id": uid, "name": NAME}, f"and which project it was made for ({row and row['project']}, want {uid})")
        t0 = time.perf_counter()
        e.libraries()
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(ms < 1000, f"listing every library known takes {ms:.0f} ms (under 1000)")

        print("== media use across projects")
        c.expect(key not in e.media_use([key]), "ingested but in no clip: not used")
        clip = e.add_clip("cam", key)
        b = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: [clip]})
        u = e.media_use([key])[key]
        c.expect(len(u) == 1 and u[0]["open"] and u[0]["bins"] == ["Dailies"] and u[0]["sequences"] == [], f"a clip in a bin: in the bin only ({u})")
        seq = e.add_sequence("scene 1", (24000, 1001))
        e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 48 * F, 0)
        u = e.media_use([key])[key]
        c.expect(u[0]["sequences"] == ["scene 1"], f"cut in: the open project's use as it is now ({u[0]['sequences']})")
        e.close_project()
        e.open_project(path("Other"))
        sub = e.add_clip("cam", key)
        s2 = e.add_sequence("trailer", (24000, 1001))
        e.add_track(s2, "video", "V1")
        e.edit_source("overwrite", s2, sub, ["V1"], 0, 24 * F, 0)
        e.close_project()
        u = {x["name"]: x for x in e.media_use([key])[key]}
        c.expect(set(u) == {NAME, "Other"} and u["Other"]["sequences"] == ["trailer"] and not any(x["open"] for x in u.values()),
                 f"and in each project as saved ({ {n: x['sequences'] for n, x in u.items()} })")
        c.expect(set(e.media_use()) >= {key}, "with no keys asked: every key used")

        print("== the Media tab")
        e.open_project(path(NAME))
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
                if test():
                    return True
                settle(0.05)
            return test()

        settle(1.0)
        sh.widgets["bins"].instance.open_bin(b)
        settle(0.3)
        bid = f"bin-{b}"
        binp = sh.widgets[bid].instance
        win = sh.windows[0]
        ctx = A.Context(sh, sh.widgets[bid].panel)
        # Opened, the tab asks nothing of the engine on the shell's thread: its files come
        # from a thread, and are rows to build when they do. No step of the shell's while
        # they come may hold it long.
        t0 = time.perf_counter()
        A.run(A.Context(sh, None), "bin.project_media")
        ms = (time.perf_counter() - t0) * 1e3
        h = sh.widgets["project_media"]
        m = h.instance
        tctx = A.Context(sh, h.panel)
        held, t1 = 0.0, time.perf_counter()
        while not m.files and time.perf_counter() - t1 < 5:
            s0 = time.perf_counter()
            app.processEvents()
            held = max(held, (time.perf_counter() - s0) * 1e3)
            time.sleep(0.002)
        came = (time.perf_counter() - t1) * 1e3
        print(f"  (opened in {ms:.0f} ms; its files there {came:.0f} ms later, the shell held {held:.0f} ms at most)")
        c.expect(m.files and held < 60, f"the Project media tab: its files from a thread, the shell never held long ({held:.0f} ms, under 60)")
        g = sh.group_of("project_media")
        c.expect(g is not None and g is sh.group_of(bid), "a tab beside the bins")
        print("== the work band and Show")
        w = m.summary["work"]
        kind = next((k for k in ("proxies", "faces", "transcripts") if w[k]["left"]), "proxies")
        which = {"proxies": "no_proxies", "faces": "no_faces", "transcripts": "no_transcript"}[kind]
        done, left, do, _going = m.work_rows[kind]
        c.expect(m.band.isVisible() and left.text() == (f"{w[kind]['left']:,} to do" if w[kind]["left"] else PMK.DONE_WORDS[kind])
                 and done.text() == f"{w[kind]['done']:,} done" and do.isVisible() == bool(w[kind]["left"]),
                 f"the band says the engine's counts for {kind}, its button offered while some are left ({done.text()!r}, {left.text()!r}, {do.text()!r})")
        n = m.table.topLevelItemCount()
        left.click()
        app.processEvents()
        shown = [m.table.topLevelItem(i) for i in range(m.table.topLevelItemCount())]
        want = sum(1 for f in m.files if PMK.shows(f, which)) if w[kind]["left"] else n
        c.expect(m.showing == (which if w[kind]["left"] else "all") and len(shown) == want,
                 f"a click on how many are left shows just those files ({len(shown)} of {n}, {want} wanted)")
        A.run(tctx, {"action": "project_media.show", "args": {"which": "all"}})
        app.processEvents()
        c.expect(m.table.topLevelItemCount() == n and m.shown_count.text() == "", "Show All: every file again")
        c.expect(not any(m.table.topLevelItem(i).isHidden() for i in range(n)),
                 "no row is ever hidden: a list with hidden rows takes seconds to clear (only the files shown are made rows)")
        before = dict(m.row_of)
        m.files = []
        A.run(tctx, "project_media.read_again")
        until(lambda: m.files, 10)
        app.processEvents()
        c.expect(before and m.row_of == before and all(m.row_of[k] is before[k] for k in before),
                 "read again with the same files: the rows kept, only what changed set (rebuilding 23,000 took 2 s each time)")
        rows = [m.table.topLevelItem(i) for i in range(m.table.topLevelItemCount())]
        cols = [m.table.headerItem().text(k) for k in range(m.table.columnCount())]
        added, faces, used_col = cols.index("Added"), cols.index("Faces"), cols.index("Used in")
        c.expect(m.table.isSortingEnabled() and rows and rows[0].text(added) == "today" and rows[0].text(faces) in ("", "found"),
                 f"sorted by any column's heading; when each came in and whether its faces are found ({rows and (rows[0].text(added), rows[0].text(faces))})")
        c.expect(len(rows) == 1 and rows[0].text(0) == "cam" and "scene 1" in rows[0].text(used_col) and "Dailies" in rows[0].text(used_col),
                 f"its file, named as its clip, and where this project uses it ({rows and (rows[0].text(0), rows[0].text(used_col))})")
        m.files = []
        A.run(tctx, "project_media.others")
        c.expect(m.others and until(lambda: m.files and any("Other" in m.table.topLevelItem(i).text(m.table.columnCount() - 1) for i in range(m.table.topLevelItemCount())), 10),
                 "Show other projects: the column names Other, which cuts it into its trailer")
        m.files = []
        A.run(tctx, "project_media.others")
        until(lambda: m.files, 10)  # read again: its rows made anew
        rows = [m.table.topLevelItem(i) for i in range(m.table.topLevelItemCount())]
        sh.last_focused["bin"] = bid
        rows[0].setSelected(True)
        before = e.object(b)["props"].get(CONTENTS) or []
        A.run(tctx, "project_media.make_clips")
        settle(0.2)
        after = e.object(b)["props"].get(CONTENTS) or []
        new = [i for i in after if i not in before]
        c.expect(type(m).keys.get("enter") == "project_media.make_clips" and len(new) == 1 and e.object(new[0])["props"].get("editbrain.name") == "cam",
                 f"Enter makes a clip of the chosen file in the bin used last ({new})")
        e.undo()
        c.expect((e.object(b)["props"].get(CONTENTS) or []) == before, "as one step undone")
        print("== dragged from the Project media tab")

        def drop(widget, pos, mime):
            ev = QtGui.QDropEvent(QtCore.QPointF(pos), QtCore.Qt.DropAction.CopyAction, mime,
                                  QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
            widget.dropEvent(ev)
            settle(0.2)
            got = [i for i in (e.object(b)["props"].get(CONTENTS) or []) if i not in before]
            return ev.isAccepted(), got

        def a_clip(got):
            return len(got) == 1 and e.object(got[0])["props"].get("editbrain.name") == "cam"

        mime = m.table.mimeData([rows[0]])
        bar = g.tabBar()
        i = g.indexOf(sh.widgets[bid])
        g.setCurrentIndex(g.indexOf(h))
        settle(0.1)
        ok, got = drop(g, bar.mapTo(g, bar.tabRect(i).center()), mime)
        c.expect(ok and a_clip(got) and g.currentWidget() is sh.widgets[bid], f"dropped on the bin's tab: a clip of the file in that bin, the bin shown ({ok}, {got})")
        e.undo()
        ok, got = drop(binp.table, QtCore.QPoint(20, 20), mime)
        c.expect(ok and a_clip(got), f"dropped on the open bin: the same ({ok}, {got})")
        e.undo()
        g.setCurrentIndex(g.indexOf(sh.widgets["bins"]))
        settle(0.1)
        tree = sh.widgets["bins"].instance.tree
        item = next(it for it in tree.findItems("*", QtCore.Qt.MatchFlag.MatchWildcard | QtCore.Qt.MatchFlag.MatchRecursive)
                    if it.data(0, QtCore.Qt.ItemDataRole.UserRole) == b)
        ok, got = drop(tree, tree.visualItemRect(item).center(), mime)
        c.expect(ok and a_clip(got), f"dropped on the bin in the Bins panel: the same ({ok}, {got})")
        e.undo()
        ok, got = drop(tree, QtCore.QPoint(5, tree.viewport().height() - 3), mime)
        c.expect(not ok and not got, f"dropped where no bin is: nothing made ({ok}, {got})")

        print("== ingesting a file the library has")
        sh.show_panel(bid)
        settle(0.1)
        asked = []
        real_ask = sh.ask

        def answer_with(answer):
            def ask(text, choices, default=None):
                asked.append((text, dict(choices)))
                return answer if answer in choices else None
            sh.ask = ask
        answer_with("use")
        A.run(ctx, {"action": "media.ingest", "args": {"paths": [SOURCE]}})
        sh.ask = real_ask
        said = sh.windows[0].statusBar().currentMessage()
        there = [x for x in asked if x[0] == f"{os.path.basename(SOURCE)} is in the library already."]
        c.expect(there and list(there[0][1].values()) == ["Use the one there", "Ingest it again, replacing it"],
                 f"File ▸ Ingest, into the bin used last: a file in the library already asks first, use the one there or ingest it again ({asked})")
        c.expect(said.startswith("Already in the library, not ingested again") and said.endswith(os.path.basename(SOURCE)), f"used: not ingested again, and says so ({said!r})")

        print("== a drop from outside is given the files its drag carried")
        # Under Hyprland the drop of a drag from the file manager reads the clipboard
        # (drops.py): the window is sent the drag carrying one file, then a drop that
        # reads other text, as the desktop sends it, through the window as Qt's own are.
        sh.show_panel(bid)
        settle(0.2)
        handle = win.windowHandle()
        view = binp.table.viewport()
        at = QtCore.QPointF(view.mapTo(win, QtCore.QPoint(view.width() // 2, view.height() - 5)))
        taken = []
        real_ingest = binp.ingest
        binp.ingest = lambda paths=None, **kw: taken.append(list(paths or []))

        def files(*lines):
            d = QtCore.QMimeData()
            d.setData("text/uri-list", QtCore.QByteArray("".join(f"{x}\r\n" for x in lines).encode()))
            d.setData("text/plain", QtCore.QByteArray("\n".join(lines).encode()))
            return d

        def outside_drag(carried, dropped):
            acts, left = QtCore.Qt.DropAction.CopyAction, QtCore.Qt.MouseButton.LeftButton
            none = QtCore.Qt.KeyboardModifier.NoModifier
            QtWidgets.QApplication.sendEvent(handle, QtGui.QDragEnterEvent(at.toPoint(), acts, carried, left, none))
            QtWidgets.QApplication.sendEvent(handle, QtGui.QDragMoveEvent(at.toPoint(), acts, carried, left, none))
            drop = QtGui.QDropEvent(at, acts, dropped, left, none)
            QtWidgets.QApplication.sendEvent(handle, drop)
            settle(0.2)
            return drop.isAccepted()

        url = QtCore.QUrl.fromLocalFile(SOURCE).toString()
        ok = outside_drag(files(url), files("text copied in a terminal", "and another line"))
        c.expect(ok and taken == [[SOURCE]], f"dropped on a bin reading the clipboard's text: given the file the drag carried, and taken ({ok}, {taken})")
        taken.clear()
        ok = outside_drag(files(url), files(url))
        c.expect(ok and taken == [[SOURCE]], f"dropped reading as it entered: taken as it is ({ok}, {taken})")
        binp.ingest = real_ingest

        print("== ingesting into a bin leaves the bins in view")
        dropped = os.path.join(a.dir, "dropped.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:size=640x360:rate=24000/1001:duration=2",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", dropped], check=True)
        sh.show_panel(bid)
        settle(0.2)
        clips_before = set(binp.by_id)
        # Ingest paused while it is dropped, so its row is there to be seen: a small file
        # on a fast drive is in, and its clip made, before the shell next asks status.
        e.pause_ingest(True)
        answer_with("keep")
        dropped_jobs = binp.ingest(paths=[dropped])
        sh.ask = real_ask
        settle(0.3)
        pw = getattr(sh, "projects_window", None)
        c.expect(g.currentWidget() is sh.widgets[bid] and not (pw is not None and pw.isVisible()),
                 "files ingested into a bin bring nothing over the bins")
        t0 = time.time()
        while time.time() - t0 < 5 and not binp.incoming.jobs:
            settle(0.1)
        c.expect([os.path.basename(j.source) for j in binp.incoming.jobs] == ["dropped.mp4"],
                 f"the file shows coming in, at the bin's foot ({[os.path.basename(j.source) for j in binp.incoming.jobs]}; status: "
                 f"{[(os.path.basename(j.source), j.state, j.bin) for j in e.status().ingest if os.path.basename(j.source) == 'dropped.mp4']}, the bin {bid})")
        e.pause_ingest(False)
        # The file's clip is the engine's to make and put in the bin once it is in (Ingest
        # with the bin), whether the shell is there then or not.
        c.expect(len(dropped_jobs) == 1, f"a file on its way into a bin is the engine's to finish ({len(dropped_jobs)} asked)")
        handed_job = (dropped_jobs[0]["library"], dropped_jobs[0]["job"])
        t0 = time.time()  # finished before pausing, below
        while time.time() - t0 < 120 and any(j.state in ("queued", "running") for j in e.status().ingest):
            settle(0.2)

        print("== pausing and canceling from the jobs pop-up")
        try:
            A.run(A.Context(sh, None), "window.jobs")
            settle(0.2)
            pop = sh.jobs_popup
            pop.pause.click()
            c.expect(until(lambda: e.status().ingest_paused and pop.pause.text() == "Resume", 5),
                     f"Pause pauses ingest, the button now Resume ({pop.pause.text()!r})")
            pop.hide()
            fresh = os.path.join(a.dir, "paused.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:size=640x360:rate=24000/1001:duration=2",
                            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", fresh], check=True)
            asked.clear()
            answer_with("keep")
            binp.ingest(paths=[fresh])
            sh.ask = real_ask
            paused_q = [x for x in asked if x[0].startswith("Ingest is paused")]
            c.expect(paused_q and list(paused_q[0][1].values()) == ["Resume ingest", "Keep it paused"] and e.status().ingest_paused,
                     f"ingesting while paused asks whether to resume; kept paused ({asked[:2]})")
            settle(0.6)
            waiting = [j for j in e.status().ingest if j.source == os.path.realpath(fresh) or j.source == fresh]
            c.expect(waiting and waiting[-1].state == "queued", f"its job waits ({[j.state for j in waiting]})")
            A.run(A.Context(sh, None), "window.jobs")
            settle(0.2)
            pop.cancel.click()
            settle(0.3)
            waiting = [j for j in e.status().ingest if j.job == waiting[-1].job and j.library == waiting[-1].library]
            c.expect(waiting and waiting[0].state == "cancelled", f"Cancel: every job not finished canceled ({[j.state for j in waiting]})")
            c.expect(until(lambda: [(os.path.basename(j.source), j.state) for j in binp.incoming.jobs] == [("paused.mp4", "cancelled")], 5),
                     f"its row stays at the bin's foot, canceled ({[(os.path.basename(j.source), j.state) for j in binp.incoming.jobs]})")
            binp.retry_incoming(waiting[0].library, waiting[0].job)
            settle(0.6)
            again = [j for j in e.status().ingest if j.source == waiting[0].source and j.library == waiting[0].library]
            c.expect(again and again[-1].state == "queued" and len(again) == 1,
                     f"Try again on its row queues it again, one line for it ({[(j.job, j.state) for j in again]})")
            pop.pause.click()
            c.expect(until(lambda: not e.status().ingest_paused and pop.pause.text() == "Pause", 5), "Resume resumes it")
            pop.hide()
            t0 = time.time()
            while time.time() - t0 < 120 and any(j.state in ("queued", "running") for j in e.status().ingest):
                settle(0.2)
            again = [j for j in e.status().ingest if j.source == waiting[0].source and j.library == waiting[0].library]
            c.expect(again and again[-1].state == "done", f"and it is ingested ({[j.state for j in again]})")

            print("== fast-track ingest")
            said = []
            real_say = sh.say
            sh.say = lambda text, *a_, **k_: said.append(text) or real_say(text, *a_, **k_)
            A.run(A.Context(sh, None), {"action": "ingest.fast_track", "args": {"on": True}})
            t0 = time.time()
            while time.time() - t0 < 5 and not getattr(sh, "fast_track", False):
                settle(0.1)
            A.run(A.Context(sh, None), "window.jobs")
            settle(0.2)
            bar = getattr(win, "fast_track_bar", None)
            tl = sh.widgets.get("timeline")
            c.expect(e.status().ingest_fast_track and sh.fast_track and pop.fast.isChecked() and pop.fast.text() == "Fast-track: I'm not editing",
                     "on: the engine says so, the pop-up's switch on")
            pop.hide()
            c.expect(bar is not None and bar.isVisible() and "Fast-tracking ingest" in bar.text.text(), f"a bar says why editing waits ({bar.text.text() if bar else None!r})")
            c.expect(tl is not None and not tl.isEnabled(), "the timeline is grayed")
            said.clear()
            A.run(ctx, "editbrain.play_stop")
            c.expect(said and "fast-tracking ingest" in said[-1], f"playing is refused, saying why ({said[-1:]})")
            bar.back.click()
            t0 = time.time()
            while time.time() - t0 < 5 and getattr(sh, "fast_track", False):
                settle(0.1)
            c.expect(not e.status().ingest_fast_track and not sh.fast_track and not bar.isVisible() and tl.isEnabled(),
                     "Back to editing: off, the bar gone, the timeline back")
            sh.say = real_say
        finally:
            e.pause_ingest(False)
            e.fast_track_ingest(False)
        # The file ingested into the bin earlier: in by now (unless canceled above), its
        # clip in the bin, made by the engine, once.
        j = next((x for x in e.status().ingest if (x.library, x.job) == handed_job), None)
        if j is not None and j.state in ("queued", "running", "done"):
            t0 = time.time()
            new = []
            while time.time() - t0 < 60 and not new:
                settle(0.3)
                new = [o for o in e.objects(ids=[i for i in (e.object(binp.bin)["props"].get("editbrain.contents") or []) if i not in clips_before])
                       if o["props"].get("editbrain.name") == "dropped"]
            settle(1.0)
            new = [o for o in e.objects(ids=[i for i in (e.object(binp.bin)["props"].get("editbrain.contents") or []) if i not in clips_before])
                   if o["props"].get("editbrain.name") == "dropped"]
            c.expect(len(new) == 1, f"the file ingested into the bin is a clip in it, made by the engine, once ({len(new)}; its job {j.state}, {j.note!r})")
        else:
            print(f"  (the file ingested into the bin was {j.state if j else 'cleared'}: no clip expected)")

        print("== files that can be cut as they are: asked at ingest")
        from editbrain_shell import ingest_again as IA
        inside_dir = os.path.join(root, "originals check")
        os.makedirs(inside_dir, exist_ok=True)

        def prores(path):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24000/1001:duration=1", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=48000:duration=1", "-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le",
                            "-c:a", "pcm_s24le", "-ac", "1", path], check=True)
        # Outside every media location (outside_folder), not in the run's folder.
        out_dir = outside_folder(e, "m7c_media")
        inside, inside2, outside = os.path.join(inside_dir, "inside.mov"), os.path.join(inside_dir, "inside two.mov"), os.path.join(out_dir, "outside.mov")
        for f in (inside, inside2, outside):
            prores(f)
        asked = []
        real_ask = sh.ask

        def answering(answer):
            def ask(text, choices, default=None):
                asked.append((text, dict(choices)))
                return answer
            sh.ask = ask
        ctx_ = binp.ctx  # a panel's own context: it asks through the shell
        e.set_preference(IA.ORIGINALS, "ask")
        try:
            answering("in_place")
            got = IA.ask_originals(ctx_, [inside])
            c.expect(got is False and len(asked) == 1 and "ProRes Standard" in asked[0][0] and "can be cut as it is" in asked[0][0] and list(asked[0][1]) == ["in_place", "copy"],
                     f"a ProRes file inside a media location: asked, Use where it is or Copy as it is ({asked[-1:]}, {got})")
            answering("copy")
            c.expect(IA.ask_originals(ctx_, [inside]) is True, "Copy as it is: copied")
            answering(None)
            c.expect(IA.ask_originals(ctx_, [inside]) is None, "the question turned down: nothing is ingested")
            asked.clear()
            answering("copy")
            got = IA.ask_originals(ctx_, [outside])
            c.expect(got is True and len(asked) == 1 and list(asked[0][1]) == ["copy"] and "outside every media location" in asked[0][0],
                     f"one outside every media location: only Copy as it is is offered, saying why ({asked[-1:]})")
            asked.clear()
            c.expect(IA.ask_originals(ctx_, [dropped]) is False and not asked, "a file that has to be transcoded: nothing asked")
            # The first ingest on a machine with no media location: a folder on the largest drive offered.
            import collections
            import types

            from editbrain import volumes as VO
            from editbrain_shell import choosers as CH
            said, chosen = [], []
            Use = collections.namedtuple("Use", "total used free")
            GB = 1000 ** 3
            sizes = {"/": Use(500 * GB, 100 * GB, 400 * GB), "/big": Use(4000 * GB, 0, 4000 * GB), "/full": Use(8000 * GB, 7990 * GB, 10 * GB)}
            real_access, os.access = os.access, lambda p, m: True if p in sizes else real_access(p, m)
            try:
                got = VO.media_default(drives=list(sizes), usage=lambda d: sizes[d], home="/home/sam")
                c.expect(got and got["drive"] == "/big" and got["path"] == os.path.join("/big", VO.FOLDER),
                         f"the largest drive with room, its folder at the top of the drive; a larger one that is full is passed over ({got})")
                got = VO.media_default(drives=["/", "/full"], usage=lambda d: sizes[d], home="/home/sam")
                c.expect(got and got["path"] == os.path.join("/home/sam", "Movies" if sys.platform == "darwin" else "Videos", VO.FOLDER),
                         f"on the home's own drive: in its video folder ({got and got['path']})")
                c.expect(VO.media_default(drives=["/full"], usage=lambda d: sizes[d], home="/home/sam") is None, "no drive with room: none offered")
            finally:
                os.access = real_access
            c.expect(all(os.path.isdir(d) for d in VO.local_drives()), f"this machine's own drives are listed ({VO.local_drives()})")
            if sys.platform == "darwin":
                # "/" is the sealed system, mounted read-only; the home is on its drive all the same.
                c.expect("/" in VO.local_drives() and os.stat("/").st_dev == os.stat(os.path.expanduser("~")).st_dev,
                         f"macOS: the system's drive listed, the home folder on it ({VO.local_drives()})")

            class Bare:  # an engine with a project that has no library, on a machine with no media location
                def view(self, _i):
                    return {1: {}}

                def status(self):
                    return types.SimpleNamespace(linked_locations=[], read_only_locations=[], media_locations={}, storage=[])

                def set_media_location(self, name, path):
                    chosen.append((name, path))

            answer_now, folder_now, offer_now = [None], [""], [None]

            def bare_ask(text, choices, default=None):
                asked.append((text, dict(choices), default))
                return answer_now[0]
            bare = types.SimpleNamespace(engine=Bare(), ask=bare_ask, say=said.append)
            real_folder, CH.folder = CH.folder, lambda *_a, **_k: (chosen.append("chooser"), folder_now[0])[1]
            real_default, VO.media_default = VO.media_default, lambda *_a, **_k: offer_now[0]
            try:
                asked.clear()
                offered = os.path.join(out_dir, "big drive", VO.FOLDER)
                offer_now[0] = {"path": offered, "drive": os.path.join(out_dir, "big drive"), "free": 3000 * GB, "total": 4000 * GB}
                got = IA.choose_location(bare, None)
                c.expect(got is None and len(asked) == 1 and "media location" in asked[0][0] and "largest drive" in asked[0][0] and "4,000 GB" in asked[0][0]
                         and list(asked[0][1]) == ["use", "choose"] and asked[0][2] == "use" and not chosen and not os.path.exists(offered)
                         and said == ["Nothing ingested: no folder for media was chosen"],
                         f"no media location yet: a folder on the largest drive offered, Enter taking it; turned down, nothing made and it is said ({said})")
                answer_now[0] = "use"
                del said[:]
                got = IA.choose_location(bare, None)
                c.expect(got == "editbrain-media" and os.path.isdir(offered) and chosen == [("editbrain-media", offered)] and not said,
                         f"Use it: the folder made, a media location by its name, no chooser, and the ingest goes on ({got})")
                answer_now[0] = "choose"
                del chosen[:]
                got = IA.choose_location(bare, None)
                c.expect(got is None and chosen == ["chooser"] and said == ["Nothing ingested: no folder for media was chosen"],
                         "Choose another folder, the chooser closed with none: nothing ingested, and it is said")
                folder_now[0] = os.path.join(out_dir, "My Media")
                del chosen[:], said[:]
                got = IA.choose_location(bare, None)
                c.expect(got == "My-Media" and chosen == ["chooser", ("My-Media", folder_now[0])] and not said,
                         f"a folder chosen there: made a media location by its name ({got})")
                offer_now[0] = None
                asked.clear()
                del chosen[:]
                got = IA.choose_location(bare, None)
                c.expect(got == "My-Media" and list(asked[0][1]) == ["choose"] and chosen[0] == "chooser", "no drive to offer: asked to choose the folder")
            finally:
                CH.folder, VO.media_default = real_folder, real_default
            asked.clear()
            e.set_preference(IA.ORIGINALS, "in_place")
            c.expect(IA.ask_originals(ctx_, [inside]) is False and not asked, "set to Use where they are: not asked")
            e.set_preference(IA.ORIGINALS, "copy")
            c.expect(IA.ask_originals(ctx_, [inside]) is True and not asked, "set to Copy as they are: not asked, copied")
            # From a bin, the whole way: asked, answered Copy, the file goes into the library as it is.
            e.set_preference(IA.ORIGINALS, "ask")
            answering("copy")
            jobs_ = binp.ingest(paths=[inside2])
            done_ = wait(jobs_) if jobs_ else []
            c.expect(len(asked) == 1 and done_ and done_[0].state == "done" and "copied into the library as it is" in done_[0].note,
                     f"ingested into a bin and answered Copy: copied into the library as it is ({[(j.state, j.note) for j in done_]}, asked {len(asked)})")
        finally:
            sh.ask = real_ask
            e.set_preference(IA.ORIGINALS, "in_place")
            shutil.rmtree(inside_dir, ignore_errors=True)
            shutil.rmtree(out_dir, ignore_errors=True)
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        for sh in shells:
            sh.close()
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        e.set_project_folder(FOLDER, "")
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        for d in made:
            shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7c media check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
