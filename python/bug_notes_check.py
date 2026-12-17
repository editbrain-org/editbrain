"""Bug notes: Help ▸ Note a bug… keeps what went wrong with what a fix needs.

    .venv/bin/python python/bug_notes_check.py --dir /tmp/bugnotes

- A command run, what the shell says and an error it did not expect are in the trail of
  what was done lately, in order; the same thing again at once counts up.
- Note a bug… shows a box (one primary, Save note, on the right; Cancel and Save and send… left of it);
  canceled, nothing is kept.
- Saved, the note is a folder of its own under bugs/ beside the logs, with note.md (the
  words typed, the project, what led up to it, the ends of both logs) and
  screenshot.png, taken before the box showed.
- A script gives the text and no box shows; two notes in a second are two folders.
- Note a bug… is on F12 and the Help menu, with Open the bug notes folder.
"""

import argparse
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets

    from editbrain_shell import actions as A
    from editbrain_shell import bug_notes, errors, trail
    from editbrain_shell import controls as C
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    hooks = (sys.excepthook, threading.excepthook)
    sh = None

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def notes():
        try:
            return sorted(os.listdir(bug_notes.folder()))
        except OSError:
            return []

    try:
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        errors.install(sh)
        settle(1.0)
        ctx = A.Context(sh, sh.focused_panel())
        before = notes()

        print("== the trail of what was done lately")
        trail.clear()
        A.run(ctx, "help.context")
        settle(0.2)
        sh.say("bug notes check: a line said")

        def broken():
            raise RuntimeError("the bin had nowhere to go")
        QtCore.QTimer.singleShot(0, broken)
        settle(0.5)
        if getattr(sh.windows[0], "notice", None) is not None:
            sh.windows[0].notice.hide()
        got = [(kind, text) for _t, kind, text, _n in trail.recent()]
        kinds = [k for k, _ in got]
        c.expect(any(k == "did" and "(help.context)" in t for k, t in got), f"a command run is in it by its title and name ({got[:1]})")
        c.expect(("said", "bug notes check: a line said") in got, "what the shell said is in it")
        c.expect(any(k == "error" and "RuntimeError: the bin had nowhere to go" in t for k, t in got), "an error is in it, by what it was")
        c.expect("did" in kinds and "error" in kinds and kinds.index("did") < len(kinds) - 1 - kinds[::-1].index("error"), "in the order they happened")
        n0 = len(trail.recent())
        for _ in range(3):
            trail.did("did", "Step forward a frame (editbrain.step_forward)")
        last = trail.recent()[-1]
        c.expect(len(trail.recent()) == n0 + 1 and last[3] == 3 and "(×3)" in trail.lines([last])[0], f"the same again at once counts up ({trail.lines([last])[0]!r})")

        print("== the box, canceled")
        seen = {}

        # The check answers the box itself: the unanswered-question guard (shell.py), which
        # cancels a dialog left waiting while checking, is paused while it shows:
        # the guard looks every 200 ms and the answer comes
        # at 300, so the box would always be canceled first.
        from editbrain_shell import shell as S
        guard = getattr(S.unanswered_guard, "timer", None)

        def answering(after):
            if guard is not None:
                guard.stop()
            QtCore.QTimer.singleShot(300, after)

        def look_and(then):
            b = getattr(sh, "note_box", None)
            if guard is not None:
                guard.start()
            if b is None:
                return
            buttons = b.findChildren(C.Button)
            seen["buttons"] = [x.text() for x in buttons]
            seen["placeholder"] = b.text.placeholderText()
            b.grab().save(os.path.join(a.dir, "note_box.png"))
            then(b)
        answering(lambda: look_and(lambda b: b.reject()))
        got = A.ACTIONS["help.note_bug"].fn(ctx)
        c.expect(seen.get("buttons") == ["Cancel", "Save and send…", "Save note"], f"the box has Cancel, Save and send…, then Save note on the right ({seen.get('buttons')})")
        c.expect(got is None and notes() == before, "canceled, nothing is kept")

        print("== the box, saved")

        def fill(b):
            b.text.setPlainText("Fit does nothing\nExpected the clips to rescale.")
            b.accept()
        answering(lambda: look_and(fill))
        path = A.ACTIONS["help.note_bug"].fn(ctx)
        new = [n for n in notes() if n not in before]
        c.expect(path is not None and len(new) == 1 and os.path.dirname(path) == bug_notes.folder() and os.path.dirname(bug_notes.folder()) == os.path.dirname(errors.path()),
                 f"a folder of its own under bugs/ beside the logs ({path})")
        text = open(os.path.join(path, "note.md"), encoding="utf-8").read() if path else ""
        c.expect(text.startswith("# Bug note: Fit does nothing") and "Expected the clips to rescale." in text, "note.md has the words typed, the first line its title")
        machine = {x.split(":", 1)[0][2:]: x.split(":", 1)[1].strip() for x in text.splitlines() if x.startswith(("- Computer:", "- Processor:", "- Memory:", "- Graphics:", "- Screens:"))}
        import socket
        c.expect("threads)" in machine.get("Processor", "") and machine.get("Memory", "").endswith(" GB") and machine.get("Graphics") and " Hz" in machine.get("Screens", "")
                 and socket.gethostname().lower() not in " ".join(machine.values()).lower(),
                 f"what the machine is: processor, memory, graphics card and screens, and not its name on the network ({machine})")
        c.expect("- Interface: Classic" in text, f"the interface it was in ({[x for x in text.splitlines() if x.startswith('- Interface')]})")
        c.expect("- Project: " in text and "- Project: not read" not in text, f"the project ({[x for x in text.splitlines() if x.startswith('- Project')]})")
        c.expect("(help.context)" in text and "bug notes check: a line said" in text and "RuntimeError: the bin had nowhere to go" in text and "(help.note_bug)" not in text.split("## Chosen")[0],
                 "what led up to it, without the note's own command")
        c.expect("## shell.log" in text and "error: Traceback" in text.split("## shell.log")[1] and "## engine.log" in text, "the ends of both logs")
        # Save and send: the Send box waits for the picture; the shell does not.
        from editbrain_shell import bug_send
        slow = threading.Thread(target=time.sleep, args=(0.4,))
        opened, real_review, real_saving = [], bug_send.review, sh.note_saving
        bug_send.review = lambda _sh, folder: opened.append((folder, slow.is_alive()))
        try:
            sh.note_saving = slow
            slow.start()
            t0 = time.perf_counter()
            bug_notes._send_when_saved(sh, path)
            asked = (time.perf_counter() - t0) * 1000
            settle(0.8)
        finally:
            bug_send.review, sh.note_saving = real_review, real_saving
        c.expect(asked < 50 and opened == [(path, False)], f"Save and send: the Send box opens once the picture is written, the shell not held meanwhile ({asked:.0f} ms, {opened})")
        shot = os.path.join(path, "screenshot.png") if path else ""
        if getattr(sh, "note_saving", None) is not None:
            sh.note_saving.join()  # the picture is written on a thread
        c.expect(os.path.exists(shot) and os.path.getsize(shot) > 1000 and "- Picture: screenshot.png" in text, "screenshot.png, the window's picture")
        c.expect(sh.windows[0].statusBar().currentMessage().startswith("Bug note saved: "), "the status bar says where it was saved")

        print("== from a script")
        p1 = A.ACTIONS["help.note_bug"].fn(ctx, text="one")
        p2 = A.ACTIONS["help.note_bug"].fn(ctx, text="two")
        c.expect(getattr(sh, "note_box", None) is None and p1 != p2 and os.path.exists(os.path.join(p1, "note.md")) and os.path.exists(os.path.join(p2, "note.md")),
                 f"text given: no box, and two in a second are two folders ({os.path.basename(p1)!r}, {os.path.basename(p2)!r})")

        print("== where it is")
        names = [name for _q, name in sh.menu_items]
        c.expect("help.note_bug" in names and "help.bug_notes" in names, "Help ▸ Note a bug… and Open the bug notes folder are there")
        c.expect(sh.key_text("help.note_bug") == "F12", f"on F12 ({sh.key_text('help.note_bug')!r})")
    finally:
        sys.excepthook, threading.excepthook = hooks
        if sh is not None:
            try:
                sh.quit()
            except Exception:  # noqa: BLE001
                pass
        if saved.get(LAYOUT) is not None:
            e.set_preference(LAYOUT, saved[LAYOUT])
    print(f"Bug notes check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
