"""The activity indicator, several folders and bookmarks in the ingest chooser, and
ingesting files copied in the file manager (Ctrl+V), in the shell.

    .venv/bin/python python/activity_check.py --dir /tmp/activity

- Idle, the status bar's indicator is hidden; with ingest and transcription going it
  shows "Ingesting 3 of 5 · Transcribing 2" with a turning spinner, every job in its tip.
- A job that fails while it shows says "1 failed" and stays once the rest are done,
  until clicked (which opens the jobs pop-up); failures from before the shell came
  are not news.
- The shell's own work (the transcriber being set up) shows too.
- The ingest chooser's side: home, the user's own, the file manager's bookmarks, the
  project folders and the folders ingested from lately, each once; it takes several
  folders (its views choose many).
- Ctrl+V in a bin ingests into it the files copied in the file manager (a
  text/uri-list, as Files puts it on the clipboard); with none, it says so.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, test_media  # noqa: E402
from editbrain.v1 import control_pb2 as ctl  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell import activity as AC
    from editbrain_shell import choosers as CH
    from editbrain_shell import transcribe_setup as TS
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("ingest.")
    sh = None
    try:
        cut(e, a.dir)
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)

        def status(ingest=(), transcribing=(), failed_before=False):
            st = ctl.Status()
            for n, state in enumerate(ingest):
                st.ingest.add(library="/lib", job=n + 1, state=state)
            for n, state in enumerate(transcribing):
                st.transcribing.add(key=f"lib#{n}", state=state)
            return st

        print("== the indicator")
        ind = AC.indicator(sh)
        AC.follow = lambda *_a: None  # the engine's own status, streaming, kept out: these are made up
        ind.seen = None
        ind.follow(status(ingest=["failed"]))  # a failure from before: not news
        settle(0.2)
        c.expect(ind is not None and ind.isHidden(), f"idle (an old failure aside), hidden ({ind and ind.text!r})")
        ind.follow(status(ingest=["failed", "done", "running", "queued", "queued"], transcribing=["running", "queued", "done"]))
        settle(0.3)
        c.expect(ind.isVisible() and ind.text == "Ingesting 3 of 5 · Transcribing 2", f"going: one short line ({ind.text!r})")
        c.expect(ind.spin.isActive() and "Ingest:" in ind.toolTip() and "Transcription:" in ind.toolTip(), "a turning spinner; every job in its tip")
        c.expect(ind.parentWidget() is not None and isinstance(ind.parentWidget(), QtWidgets.QStatusBar) or ind.window() is sh.windows[0], "in the first window's status bar")
        ind.follow(status(ingest=["failed", "done", "failed", "done", "done"]))
        settle(0.3)
        c.expect(ind.isVisible() and ind.text == "1 failed" and not ind.spin.isActive(), f"done but one failed: it stays, saying so ({ind.text!r})")
        QtWidgets.QApplication.sendEvent(ind, __import__("PySide6.QtGui", fromlist=["QMouseEvent"]).QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress, QtCore.QPointF(5, 5), QtCore.QPointF(ind.mapToGlobal(QtCore.QPoint(5, 5))),
            QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        settle(0.5)
        pop = getattr(sh, "jobs_popup", None)
        c.expect(ind.isHidden(), "clicked: seen, gone")
        c.expect(pop is not None and pop.isVisible(), "and the jobs pop-up opened")
        if pop is not None:
            pop.hide()
        TS.STATE.update(state="running", step="installing whisper")
        settle(0.8)
        c.expect(ind.isVisible() and "Setting up whisper" in ind.text, f"the shell's own work shows too ({ind.text!r})")
        TS.STATE.update(state="done")
        settle(0.8)
        c.expect(ind.isHidden(), "and goes when it is done")
        # Faces: the engine's progress as status has it (made up here, as the jobs above are).
        from editbrain_shell import faces as FC
        real_follow, was = FC.follow, getattr(sh, "face_jobs", None)
        FC.follow = lambda *_a: None  # the engine's own, streaming, kept out
        try:
            fj = sh.face_jobs = FC.Jobs(sh)
            fj.follow(ctl.FacesProgress(queued=1, running=["B003_C002.mov"], done=1, workers=1))
            settle(0.8)
            c.expect(ind.isVisible() and "Finding faces 2 of 3" in ind.text and "B003_C002.mov" in ind.toolTip(),
                     f"files the engine reads for faces show, the one being read named in the tip ({ind.text!r})")
            fj.follow(ctl.FacesProgress(done=2, failed=1, workers=1), files={"queued": [], "running": [], "naming": [], "failed": [["lib#3", "the face worker failed"]]})
            settle(0.8)
            c.expect(ind.isVisible() and ind.text == "1 failed" and "the face worker failed" in ind.toolTip(), f"one that couldn't be read stays shown, why in the tip ({ind.text!r})")
            ind.seen = ind.failed | AC.shell_parts(sh)[2]
            settle(0.8)
            c.expect(ind.isHidden(), "seen, it goes")
        finally:
            FC.follow = real_follow
            if was is not None:
                sh.face_jobs = was
            else:
                del sh.face_jobs
            ind.seen = ind.failed | AC.shell_parts(sh)[2]  # the engine's own again: what it failed at before this check is not news
        from editbrain_shell import avid_convert as AV
        cv = AV.Conversion.__new__(AV.Conversion)
        cv.step, cv.stage, cv.media, cv.marks, cv.last, cv.failed = "convert", None, [1_000, 25_000], [], "media", False
        cv.running = lambda: True
        try:
            cv.mark(1_000, 0.0)
            first = cv.short()
            cv.media = [1_100, 25_000]
            cv.mark(1_100, 60.0)
            sh.avid_conversion = cv
            settle(0.8)
            c.expect(first == "Converting: media 1,000 of 25,000" and ind.isVisible()
                     and ind.text == "Converting: media 1,100 of 25,000 · 1.7 a second · about 3 h 59 min left",
                     f"an Avid conversion says how far it is, how fast and how long is left ({first!r}, {ind.text!r})")
            cv.stage = ["sequences", 0, 230]
            cv.marks = []
            cv.mark(0, 70.0)
            cv.stage = ["sequences", 10, 230]
            cv.mark(10, 100.0)
            c.expect(cv.short() == "Converting: sequence 11 of 230 · 20 a minute · about 11 min left"
                     and AV.time_left(40) == "under a minute left" and AV.time_left(35 * 60) == "about 35 min left",
                     f"then its sequences, the same ({cv.short()!r})")
        finally:
            sh.avid_conversion = None
        settle(0.8)
        c.expect(ind.isHidden(), "and goes when the conversion is done")

        print("== the conversion window's media question")
        from editbrain_shell import actions as ACT
        root = os.path.join(a.dir, "FS_SHARE")
        os.makedirs(os.path.join(root, AV.MEDIA_FOLDER, "1"), exist_ok=True)
        with open(os.path.join(root, AV.MEDIA_FOLDER, "1", "a.mxf"), "wb") as f:
            f.write(b"\0" * (20 << 20))
        place = os.path.join(a.dir, "lib-place")
        os.makedirs(place, exist_ok=True)
        rate = AV.copy_rate(root, place)
        c.expect(rate and rate > 0 and not os.listdir(place), f"a copy between the Avid media and the library's place is timed, nothing left behind ({rate and round(rate)} MB/s)")
        box = AV.ConvertBox(ACT.Context(sh, sh.focused_panel()), {"roots": [root]})
        try:
            box.locations = lambda: {"lib": place}
            s0 = {**box.settings(), "roots": [root], "location": "lib"}
            c.expect(box.media.value() == "link" and s0["copy"] is False, "the media is used where it is unless asked")
            cost, stop = box.media_cost(s0, False)
            c.expect("plays only while FS_SHARE is connected" in cost and "offline" in cost and not stop,
                     f"used where it is: says the project plays only while that share is connected ({cost})")
            box.plan = {"bytes": 2e9, "for": ""}
            box.rates[(root, place)] = 100.0
            cost, stop = box.media_cost({**s0, "copy": True}, True)
            c.expect("2 GB copied into the library" in cost and "about 1 minute at the 100 MB/s" in cost and "free there" in cost and not stop,
                     f"copied: the gigabytes, the room and how long ({cost})")
            box.plan = {"bytes": 1e18, "for": ""}
            cost, stop = box.media_cost({**s0, "copy": True}, True)
            c.expect("no room" in stop, f"more than the library's place has room for: stopped, said why ({stop})")
            if os.environ.get("EDITBRAIN_CHECK_SHOT"):  # a picture of the window, to look at
                box.plan = {"bytes": 4.2e12, "clips": 1, "sequences": 1, "files": 24030, "missing": 0, "bins": 3, "for": box.key(box.settings())}
                for value in ("link", "copy"):
                    box.media.set_value(value)
                    box.check()
                    box.show()
                    settle(0.3)
                    box.grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], f"convert_{value}.png"))
                box.hide()
            box.media.set_value("copy")
            c.expect(box.settings()["copy"] is True, "Copy into the library chosen: the conversion copies")
        finally:
            box.rate_timer.stop()
            box.deleteLater()

        print("== the media tool from the File menu")
        from editbrain_shell import media_tool_open as MT
        started = []
        real_open, real_start = MT.is_open, MT.start
        try:
            MT.is_open, MT.start = (lambda: False), (lambda: started.append(1) or True)
            ACT.run(ACT.Context(sh, sh.focused_panel()), "media_tool.open")
            first = len(started)
            MT.is_open = lambda: True
            ACT.run(ACT.Context(sh, sh.focused_panel()), "media_tool.open")
        finally:
            MT.is_open, MT.start = real_open, real_start
        c.expect(first == 1 and len(started) == 1, f"File ▸ Media tool starts it, once: asked again while it is open, it says so ({first}, {len(started)})")
        c.expect(not MT.is_open() and MT.tool_socket().endswith("media-tool.sock"), "it is told open by its own engine's socket, not editbrain's")

        print("== the ingest chooser")
        # As the shell names them (os.path.normpath: on Windows --dir comes with a / in it).
        own = os.path.normpath(os.path.join(a.dir, "own place"))
        recent = os.path.normpath(os.path.join(a.dir, "lately"))
        for d in (own, recent):
            os.makedirs(d, exist_ok=True)
        e.set_preference(CH.OWN, [own])
        e.set_preference(CH.RECENT, [recent, "/nowhere/gone"])
        places = CH.places(sh)
        c.expect(places[0] == os.path.expanduser("~") and own in places and recent in places and "/nowhere/gone" not in places,
                 f"its side: home first, the user's own, lately, only folders that are there ({places})")
        c.expect(len(places) == len(set(places)), "each once")
        c.expect(all(p in places for p in CH.gtk_bookmarks()), "the file manager's bookmarks")
        d = CH.Chooser(sh.windows[0], "t", a.dir)
        d.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
        views = [v for v in d.findChildren(QtWidgets.QAbstractItemView) if v.objectName() in ("listView", "treeView")]
        d.deleteLater()
        c.expect(len(views) == 2, "Qt's chooser has the list and tree views folders() makes choose many")

        print("== Ctrl+V in a bin")
        bid = e.add_object("editbrain.bin", {"editbrain.name": "Pasted", "editbrain.contents": []})
        tree = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "bins")
        tree.reload()
        settle(0.2)
        binp = tree.open_bin(bid)
        settle(0.3)
        got = []
        binp.ingest = lambda paths=None, **kw: got.append(paths)
        src = os.path.join(test_media("m5"), "lib")
        mime = QtCore.QMimeData()
        mime.setData("text/uri-list", (QtCore.QUrl.fromLocalFile(src).toString() + "\r\n").encode())
        QtWidgets.QApplication.clipboard().setMimeData(mime)
        settle(0.2)
        binp.paste_files()
        settle(0.3)
        c.expect(got == [[src]], f"copied in the file manager, Ctrl+V in a bin ingests it into the bin ({got})")
        c.expect(binp.keys.get("ctrl+v") == "bin.paste_files", "on Ctrl+V in a bin")
        QtWidgets.QApplication.clipboard().setMimeData(QtCore.QMimeData())
        got.clear()
        said = []
        was = binp.ctx.say
        binp.ctx.say = lambda t: said.append(t)
        binp.paste_files()
        binp.ctx.say = was
        c.expect(not got and said and said[0].startswith("Nothing to ingest"), f"nothing copied: says so ({said})")
    finally:
        if sh is not None:
            sh.quit()
        for k in (CH.OWN, CH.RECENT):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Activity check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
