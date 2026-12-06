"""The library worker (python/editbrain_library_worker, docs/media-tool.md, The Work tab): a
library's jobs done without editbrain open.

    .venv/bin/python python/library_worker_check.py --dir /tmp/lw

Stand-ins for the face worker and the transcriber (as faces_check and transcribe_check
have) on a fresh library of the check's camera file and a sound-only file:
- Its own engine: started on its own socket, a second refused, stopped with it.
- What the library has to do: faces for the picture file only, transcripts for both,
  the waveform taken away from one, proxies for the picture file.
- Paused before it starts: nothing done till carried on; then each job in turn, all
  done, nothing failed, the log written.
- Beside editbrain: Start hands the work to editbrain's engine (MakeWaveforms there for a
  waveform taken away), followed till done; with nothing running, the worker closes.
- The window: the counts, Start, and once done with Shut down ticked a countdown that
  shuts down (a stand-in) unless canceled.
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import EngineStandIn, fresh_library, stand_in_python  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from transcribe_check import FAKE  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.environ.setdefault("XDG_STATE_HOME", os.path.join(a.dir, "state"))  # its log here, not the user's
    os.environ["XDG_STATE_HOME"] = os.path.join(a.dir, "state")
    from PySide6 import QtCore, QtTest, QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    if sys.platform == "darwin":
        # The check runs Qt's events itself (processEvents), and under that a native
        # alert's own loop never runs Qt's timers: the countdown would never end. In the
        # program, under exec(), it does.
        app.setAttribute(QtCore.Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    from editbrain_library_worker import work as W
    from editbrain_library_worker import __main__ as UI

    c = Check()
    e = Engine()
    saved = e.preferences("transcribe.")
    if "library_worker" in str(saved.get("transcribe.tools", "")):  # this check's stand-in, left by a run that died: never put back
        saved.pop("transcribe.tools")
    stub = os.path.join(a.dir, "faces_stub.py")
    with open(stub, "w", encoding="utf-8") as f:
        f.write("import json, os, sys, time\nout = sys.argv[sys.argv.index('--out') + 1]\n"
                "if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'slow')): time.sleep(3)\n"
                "json.dump({'version': 1, 'fps': 2.0, 'faces': [], 'embeddings': '', 'crops': {}, 'duration': 4.0}, open(out + '.part', 'w'))\n"
                "os.replace(out + '.part', out)\n")
    os.environ["EDITBRAIN_FACES_WORKER"] = f"{sys.executable} {stub}"
    tools = os.path.join(a.dir, "tools")
    stand_in_python(os.path.join(tools, "venv"), FAKE)
    private = None
    from editbrain import runtime
    editor = os.path.join(runtime.runtime_dir(), "editbrain", f"lw-editor-{os.getpid()}.sock")  # stands in for editbrain's engine
    os.environ["EDITBRAIN_LW_EDITOR_SOCKET"] = editor
    listener = None

    def editbrain_starts():
        nonlocal listener
        listener = EngineStandIn(editor)

    def editbrain_quits():
        nonlocal listener
        if listener is not None:
            listener.close()
            listener = None
    conf = os.path.join(os.environ.get("EDITBRAIN_CONFIG", ""), "engine.conf")
    conf_before = open(conf).read() if os.path.exists(conf) else None
    try:
        e.set_preference("transcribe.tools", tools)

        print("== its own engine")
        sock = os.path.join(runtime.runtime_dir(), "editbrain", f"lw-check-{os.getpid()}.sock")  # short: a socket's path has a limit
        private = W.PrivateEngine(sock)
        pe = private.start()
        c.expect(any(True for _ in W.libraries(pe)) is not None and private.proc.poll() is None, "started on its own socket, the machine's libraries listed")
        try:
            W.PrivateEngine(sock).start()
            refused = False
        except RuntimeError as ex:
            refused = "running already" in str(ex)
        c.expect(refused, "a second is refused: one worker at a time")
        pe.close()
        proc = private.proc
        private.stop()
        c.expect(proc.poll() is not None, "stopped with it")
        with open(os.path.join(os.path.dirname(W.log_path()), "library-worker-engine.log"), encoding="utf-8") as f:
            said = f.read()
        c.expect("library only, no graphics card" in said, "its engine is the library-only one: no graphics card, no picture")
        after = open(conf).read() if os.path.exists(conf) else None
        c.expect(after == conf_before, "and it leaves the machine's engine settings as they were (its measured speeds kept)")
        private = None

        print("== what the library has to do")
        path = fresh_library(test_media("library_worker"))
        wav = os.path.join(a.dir, "sound_only.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-ar", "48000", wav], check=True)
        jobs = e.ingest(path, [test_media("m7s/src/cam.mov"), wav])
        t0 = time.time()
        while time.time() - t0 < 300:
            want = {(x["library"], x["job"]) for x in jobs}
            mine = [j for j in e.status().ingest if (j.library, j.job) in want]
            if len(mine) == 2 and all(j.state in ("done", "failed", "rejected") for j in mine):
                break
            time.sleep(0.3)
        lib = next(l for l in W.libraries(e) if any(p["path"].rstrip("/") == path.rstrip("/") for p in l["parts"]))
        media = {m.key: m for p in lib["parts"] for m in e.list_media(p["id"])}
        pic = next(m for m in media.values() if m.width)
        snd = next(m for m in media.values() if not m.width)
        peaks = os.path.join(path, "peaks", f"{snd.id}.peaks")
        if os.path.exists(peaks):
            os.remove(peaks)
        left, made = W.todo(e, lib)
        keys = {s: sorted(m.key for m in left[s]) for s in W.STAGES}
        c.expect(keys["faces"] == [pic.key], f"faces: the picture file only ({keys['faces']})")
        c.expect(snd.key in keys["transcribe"] and len(keys["transcribe"]) == (2 if pic.audio_tracks else 1), f"transcripts: each with sound ({keys['transcribe']})")
        c.expect(snd.key in keys["waveforms"], f"the waveform taken away is to do ({keys['waveforms']})")
        c.expect(pic.key in keys["proxies"] or made["proxies"] == 1, f"proxies: the picture file ({keys['proxies']}, {made['proxies']} made)")

        print("== done one after another, on its library-only engine")
        private = W.PrivateEngine(sock)
        pe = private.start()  # started now, so it knows the library just made
        lib = next(l for l in W.libraries(pe) if l["id"] == lib["id"])
        events = []
        r = W.Runner(pe.path, lib, W.STAGES, workers=2, on_change=lambda: events.append(r.stage))
        r.paused = True
        r.start()
        time.sleep(1.5)
        c.expect(r.done == 0 and not r.finished, f"paused before it starts: nothing done ({r.done})")
        r.paused = False
        t0 = time.time()
        while not r.finished and time.time() - t0 < 600:
            time.sleep(0.2)
        order = list(dict.fromkeys(s for s in events if s))
        c.expect(r.finished and not r.error and not r.failed, f"carried on, finished, nothing failed ({r.error}, {r.failed})")
        c.expect(order == [s for s in W.STAGES if left[s]], f"each job in turn ({order})")
        left2, _ = W.todo(pe, lib)
        c.expect(all(not left2[s] for s in W.STAGES), f"nothing left to do ({ {s: len(v) for s, v in left2.items()} })")
        with open(W.log_path(), encoding="utf-8") as f:
            text = f.read()
        c.expect("started on" in text and "done on" in text, f"the log says what it did ({W.log_path()})")

        print("== the window")
        os.remove(os.path.join(path, "faces", f"{pic.id}.json"))
        shut = []
        UI.shut_down = lambda: shut.append(True)
        UI.COUNTDOWN = 1
        w = UI.Window(pe)
        w.library.setCurrentIndex(w.library.findData(lib["id"]))
        app.processEvents()
        c.expect(w.counts["faces"].text().startswith("1 to do") and w.start_button.isEnabled(), f"the counts, Start ready ({w.counts['faces'].text()!r})")
        for s, t in w.ticks.items():
            t.setChecked(s == "faces")
        w.shutdown.setChecked(True)
        w.start()
        t0 = time.time()
        while not shut and time.time() - t0 < 30:
            app.processEvents()
            time.sleep(0.02)
        c.expect(shut and w.counts["faces"].text().startswith("0 to do"), f"done with Shut down ticked: a countdown, then shut down ({w.counts['faces'].text()!r})")
        w.runner = None
        w.close()

        print("== a key after Start never ticks Shut down")
        os.remove(os.path.join(path, "faces", f"{pic.id}.json"))
        shut.clear()
        w = UI.Window(pe)
        w.library.setCurrentIndex(w.library.findData(lib["id"]))
        for s, t in w.ticks.items():
            t.setChecked(s == "faces")
        w.show()
        w.activateWindow()
        QtTest.QTest.qWaitForWindowActive(w, 3000)  # on a real screen, keys go only to the active window
        app.processEvents()
        w.start_button.setFocus()
        app.processEvents()
        w.start()
        app.processEvents()
        fw = w.focusWidget()  # the window's own, active or not
        c.expect(fw is w.pause_button, f"Start grayed: focus on Pause ({type(fw).__name__} {getattr(fw, 'text', lambda: '')()!r})")
        QtTest.QTest.keyClick(fw if fw is not None else w, QtCore.Qt.Key.Key_Space)  # never None: QTest aborts the process
        app.processEvents()
        c.expect(not w.shutdown.isChecked(), "Space after Start: Shut down still unticked")
        reached = []
        for _ in range(12):  # round the window by Tab: never onto Shut down
            w.focusNextChild()
            reached.append(w.focusWidget())
        c.expect(w.shutdown.focusPolicy() == QtCore.Qt.FocusPolicy.ClickFocus and w.shutdown not in reached, "Shut down takes the keyboard by click only")
        if w.runner is not None:
            w.runner.paused = False
        t0 = time.time()
        while w.running() and time.time() - t0 < 60:
            app.processEvents()
            time.sleep(0.02)
        t0 = time.time()
        while time.time() - t0 < 2.5:  # past a countdown, were there one
            app.processEvents()
            time.sleep(0.02)
        c.expect(not w.running() and not shut, f"done, unticked: no shut down ({shut})")
        w.runner = None
        w.close()

        print("== beside editbrain")
        c.expect(not W.editbrain_open(), "editbrain not running: it may start")
        editbrain_starts()
        c.expect(W.editbrain_open(), "editbrain running: seen")
        os.remove(os.path.join(path, "faces", f"{pic.id}.json"))
        w = UI.Window(pe)
        w.library.setCurrentIndex(w.library.findData(lib["id"]))
        for s, t in w.ticks.items():
            t.setChecked(s == "faces")
        # Start beside editbrain hands the work to editbrain's engine (the check's engine
        # stands in for it): its waveform made there, followed till done.
        os.environ["EDITBRAIN_LW_EDITOR_SOCKET"] = e.path
        if os.path.exists(peaks):
            os.remove(peaks)
        w.count()
        for s, t in w.ticks.items():
            t.setChecked(s == "waveforms")
        c.expect(not w.shutdown.isEnabled() or not w.embedded, "Shut down when done: only with editbrain closed (the Work tab)")
        w.start()
        t0 = time.time()
        while not (w.runner and w.runner.finished) and time.time() - t0 < 60:
            app.processEvents()
            time.sleep(0.05)
        r1 = w.runner
        app.processEvents()
        c.expect(r1 is not None and getattr(r1, "handed", False) and r1.finished and not r1.error and r1.total == 1 and r1.done == 1 and os.path.exists(peaks),
                 f"Start while editbrain is open: the work handed to editbrain's engine (MakeWaveforms), followed till done "
                 f"({getattr(r1, 'error', None)}, {getattr(r1, 'done', None)} of {getattr(r1, 'total', None)}, {w.line.text()!r})")
        c.expect(w.line.text() == "Done in editbrain", f"and it says so ({w.line.text()!r})")
        os.environ["EDITBRAIN_LW_EDITOR_SOCKET"] = editor
        quits = []
        w.quit_app = lambda: quits.append(True)
        w.watch_editbrain()
        c.expect(quits, "open with nothing running when editbrain starts: it closes")
        w.runner = None
        w.close()
        editbrain_quits()

        open(os.path.join(a.dir, "slow"), "w").close()  # each file takes the stand-in 3 s
        w = UI.Window(pe)
        w.library.setCurrentIndex(w.library.findData(lib["id"]))
        for s, t in w.ticks.items():
            t.setChecked(s == "faces")
        quits = []
        w.quit_app = lambda: quits.append(True)
        w.start()
        t0 = time.time()
        while not (w.runner and w.runner.now) and time.time() - t0 < 10:
            app.processEvents()
            time.sleep(0.02)
        editbrain_starts()
        t0 = time.time()
        while not quits and time.time() - t0 < 15:
            app.processEvents()
            time.sleep(0.02)
        r2 = w.runner
        c.expect(quits and r2.finished and r2.stopping and r2.done == 1 and os.path.exists(os.path.join(path, "faces", f"{pic.id}.json")),
                 f"working when editbrain starts: the file it was on finished, then it stops and closes ({bool(quits)}, {r2.done})")
        w.runner = None
        w.close()
        editbrain_quits()
        os.remove(os.path.join(a.dir, "slow"))
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if private is not None:
            private.stop()
        editbrain_quits()
        e.set_preference("transcribe.tools", saved["transcribe.tools"]) if "transcribe.tools" in saved else e.set_preference("transcribe.tools", remove=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Library worker check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
