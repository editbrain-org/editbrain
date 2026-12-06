"""The prompt at startup when no project opens.

    .venv/bin/python python/startup_prompt_check.py --dir /tmp/startup-prompt

Two projects made in a project folder of the check's own, Settings ▸ Startup set to show
the Projects window, and the shell started with no project open (asked to show the
prompt on the checks' engine, EDITBRAIN_STARTUP_PROMPT=1):
- The prompt is up over the editor, not blocking it: both projects listed with their
  folder and when they were saved, the one opened last first and chosen; Open on.
- Open opens the chosen project, and the prompt goes.
- Started again with none open: Not now closes it, no project open, the Projects window
  showing as before.
- Started again: a project opened another way (the Projects window, a script) closes it
  too.

Then a person's start (EDITBRAIN_START_AS_USER=1: the project before the windows,
shell.open_at_start), the start-up notice's process stood in for:
- Open the last project on: it opens with nothing asked; the notice says Starting…,
  Opening <name>…, Building the windows…, in that order, is held up until the windows
  have drawn, then goes; the windows come up titled for the project; the stages' times
  are written.
- Settings ▸ General ▸ Open the last project at start is a tick box; off, the list of
  projects is up before any window of the editor, the notice stepped aside; Open opens
  the one chosen and the windows come up on it; Not now starts with none, the Projects
  window showing.
- The last project gone: started in one that is there.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
os.environ["EDITBRAIN_STARTUP_PROMPT"] = "1"
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    from PySide6 import QtWidgets
    from editbrain_shell import projects as P
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    folder = os.path.join(a.dir, "Projects")
    os.makedirs(folder)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    sh = None
    try:
        e.set_project_folder("startup_check", folder)
        older, newer = os.path.join(folder, "Older.ebp"), os.path.join(folder, "Newer.ebp")
        for path in (older, newer):
            e.close_project()
            e.open_project(path)
            e.add_sequence("cut", (24000, 1001))
            time.sleep(0.05)
        e.close_project()
        e.set_preference(P.STARTUP, "projects")
        e.set_preference(LAYOUT, L.default())

        def start():
            s = Shell(e)
            settle(1.0)
            return s

        print("== the prompt")
        sh = start()
        p = sh.startup_prompt
        names = [p.list.topLevelItem(k).text(0) for k in range(p.list.topLevelItemCount())] if p else []
        c.expect(p is not None and p.isVisible() and not p.isModal(), "no project open at start: the prompt is up, not blocking the editor")
        c.expect(names[:2] == ["Newer", "Older"] and p.chosen() == newer and p.open_button.isEnabled(),
                 f"both projects listed, the one opened last first and chosen ({names})")
        row = p.list.topLevelItem(0) if p else None
        c.expect(row is not None and row.text(1).endswith("Projects") and row.text(2), f"each with its folder and when it was saved ({row and row.text(1)}, {row and row.text(2)})")
        p.open_chosen()
        settle(0.5)
        c.expect(e.project().get("path") == newer and sh.startup_prompt is None and not p.isVisible(), "Open opens it, and the prompt goes")
        sh.quit()
        sh = None
        e.close_project()

        print("== not now")
        sh = start()
        p = sh.startup_prompt
        if p is not None:
            for b in p.findChildren(QtWidgets.QPushButton):
                if b.text() == "Not now":
                    b.click()
        settle(0.3)
        c.expect(p is not None and sh.startup_prompt is None and not e.project().get("open") and getattr(sh, "projects_window", None) is not None and sh.projects_window.isVisible(),
                 "Not now: no project open, the Projects and libraries window showing")
        sh.quit()
        sh = None
        e.close_project()

        print("== opened another way")
        sh = start()
        p = sh.startup_prompt
        from editbrain_shell import actions as A
        A.run(A.Context(sh, sh.focused_panel()), {"action": "project.open", "args": {"path": older}})
        settle(0.5)
        c.expect(p is not None and sh.startup_prompt is None and not p.isVisible() and e.project().get("path") == older,
                 "a project opened another way closes it too")
        sh.quit()
        sh = None
        e.close_project()

        # A person's start (shell.open_at_start): the project before the windows.
        from PySide6 import QtCore
        from editbrain_shell import busy_notice as BN
        from editbrain_shell import settings as ST
        from editbrain_shell import starting as SG
        from editbrain_shell import startup as SU
        from editbrain_shell.shell import START_AS_USER
        os.environ[START_AS_USER] = "1"

        class Fake:
            """The start-up notice's process, what it was told kept."""
            def __init__(self):
                self.hold, self.shown, self.told = True, True, []

            def send(self, msg):
                self.told.append(msg)

            def show(self, text, look):
                self.send({"show": text})

            def hide(self):
                if not self.hold:
                    self.send({"hide": True})
                    self.shown = False

            def stop(self):
                pass

        def start_as_user(then=None):
            """Started as a person's is; `then(prompt, windows up)` answers the list of projects."""
            SG.reset()
            BN.STARTING = fake = Fake()
            seen = {}

            def answer():
                p = next((w for w in app.topLevelWidgets() if isinstance(w, SU.Prompt) and w.isVisible()), None)
                if p is None:
                    return
                poll.stop()
                seen["prompt"], seen["windows"] = p, [w for w in app.topLevelWidgets() if w.isVisible() and w is not p and w.windowTitle()]
                seen["names"] = [p.list.topLevelItem(k).text(0) for k in range(p.list.topLevelItemCount())]
                seen["reason"] = " ".join(x.text() for x in p.findChildren(QtWidgets.QLabel))
                seen["told"] = list(fake.told)
                then(p)
            poll = QtCore.QTimer(interval=50)
            poll.timeout.connect(answer)
            if then is not None:
                poll.start()
            s = Shell(e)
            poll.stop()
            seen["built"] = list(fake.told)
            settle(1.0)
            return s, fake, seen

        print("== a person's start: the last project, before the windows")
        e.open_project(older)
        e.close_project()
        e.set_preference(P.STARTUP, "last")
        sh, fake, seen = start_as_user()
        said = [m.get("show") for m in fake.told if m.get("show")]
        c.expect(sh.project_path == older and sh.startup_prompt is None and "prompt" not in seen, f"Open the last project on: it opens, nothing asked ({sh.project_path})")
        c.expect(said[:1] == ["Starting editbrain…"] and "Opening Older…" in said and said.index("Opening Older…") < said.index("Building the windows…"),
                 f"the start-up notice says each stage, the project opened before the windows are built ({said})")
        c.expect(fake.told[-1] == {"hide": True} and not fake.hold and all("hide" not in m for m in seen["built"]),
                 "held up until the windows have drawn, then gone")
        c.expect(sh.windows and all("Older" in w.windowTitle() for w in sh.windows), "the windows come up on the open project")
        log = SG.line()
        c.expect(SG.SAID and all(w in log for w in ("settings and panels", "opening Older", "windows", "first draw")),
                 f"how long each stage took is written in the log ({log})")
        print("== a project's transcripts still being read at start")
        import types

        class Reading:
            """An engine whose Status says so many transcripts are still to read, in turn."""

            def __init__(self, lefts):
                self.lefts, self.asked = list(lefts), 0

            def status(self):
                n = self.lefts[min(self.asked, len(self.lefts) - 1)]
                self.asked += 1
                return types.SimpleNamespace(words_pending=n[0], summaries_reading=n[1])

        real, lines = sh.engine, []
        sh.INDEX_GRACE_S, sh.INDEX_EVERY_S = 0.05, 0.01
        try:
            st = real.status()
            c.expect(st.words_pending == 0 and st.summaries_reading == 0 and sh.read_index("Older", lines.append) is False and not lines,
                     f"none to read: the start goes straight on, nothing said ({st.words_pending}, {st.summaries_reading}, {lines})")
            sh.engine = Reading([(40, 12), (3, 0), (0, 0)])
            c.expect(sh.read_index("Older", lines.append) is False and not lines, f"a few, read in a moment: nothing said ({lines})")
            sh.engine = Reading([(500, 480)] * 12 + [(300, 280), (100, 0), (0, 20), (0, 0)])
            waited = sh.read_index("Older", lines.append)
            c.expect(waited is True and lines[0] == "Reading Older's transcripts: 0 of 500…" and "Reading Older's transcripts: 200 of 500…" in lines
                     and lines[-1] == "Reading Older's transcripts: 480 of 500…" and sh.engine.asked == 16,
                     f"thousands, a machine's first time: the notice says how far it has got, and the start waits until none are left ({lines[:1]} … {lines[-2:]})")
        finally:
            sh.engine = real
            del sh.INDEX_GRACE_S, sh.INDEX_EVERY_S
        sh.quit()
        sh = None
        e.close_project()

        print("== Open the last project off: the projects listed first")
        row = next(r for r in ST.settings() if P.STARTUP in r.keys)
        import types
        ctx = types.SimpleNamespace(engine=e)
        c.expect(row.control == "toggle" and row.value(ctx) is True, f"Settings ▸ General ▸ {row.title}: a tick box, on")
        row.set(ctx, False)
        c.expect(e.preferences(P.STARTUP).get(P.STARTUP) == "projects" and row.value(ctx) is False, "off: the list of projects at start")
        sh, fake, seen = start_as_user(lambda p: p.open_chosen())
        c.expect("prompt" in seen and seen["windows"] == [] and seen["names"][:2] == ["Older", "Newer"],
                 f"the projects are listed before any window of the editor is up ({seen.get('names')}, windows {seen.get('windows')})")
        c.expect(seen.get("told", [None])[-1] == {"hide": True}, "the start-up notice steps aside while it asks")
        said = [m.get("show") for m in fake.told if m.get("show")]
        c.expect(sh.project_path == older and "Opening Older…" in said and sh.startup_prompt is None, f"Open: the one chosen opens, then the windows come up on it ({sh.project_path}, {said})")
        sh.quit()
        sh = None
        e.close_project()

        print("== asked to quit while the list is up")
        # A script or the Assistant asks (shell.quit): the list goes and the start ends
        # there. It stayed up before, with the engine stopped and no window ever built.
        ended, built = False, None
        try:
            # (Closed here after five seconds if quitting leaves it up, so that fails and does not wait forever.)
            built = start_as_user(lambda p: (QtCore.QTimer.singleShot(5000, p.close), p.shell.quit()))
        except SystemExit:
            ended = True
        settle(0.3)
        left = [w for w in app.topLevelWidgets() if isinstance(w, SU.Prompt) and w.isVisible()]
        c.expect(ended and built is None and not left, f"the start ends and the list is gone (ended {ended}, a shell built {built is not None}, lists left {len(left)})")

        print("== Not now, and a last project that is gone")
        sh, fake, seen = start_as_user(lambda p: p.later_button.click())
        c.expect("prompt" in seen and sh.project_path is None and not e.project().get("open") and getattr(sh, "projects_window", None) is not None and sh.projects_window.isVisible(),
                 "Not now: the editor comes up with no project open, the Projects and libraries window showing")
        sh.quit()
        sh = None
        row.set(ctx, True)
        gone = os.path.join(folder, "Gone.ebp")
        e.open_project(gone)
        e.close_project()
        os.remove(gone)
        sh, fake, seen = start_as_user(lambda p: p.open_chosen())
        # The engine's recent list leaves out one that is gone: the one before it opens;
        # were none left, the list would ask.
        c.expect(sh.project_path not in (None, gone) and e.project().get("open"), f"the last project gone: started in one that is there ({sh.project_path})")
    finally:
        os.environ.pop("EDITBRAIN_START_AS_USER", None)
        try:
            from editbrain_shell import busy_notice as BN
            BN.STARTING = None
        except Exception:  # noqa: BLE001
            pass
        if sh is not None:
            sh.quit()
        e.set_project_folder("startup_check", "")
        e.set_preference(P.STARTUP, saved.get(P.STARTUP)) if saved.get(P.STARTUP) is not None else e.set_preference(P.STARTUP, remove=True)
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Startup prompt check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
