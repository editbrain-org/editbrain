"""Bug notes: Help ▸ Note a bug… writes down what went wrong the moment it does, with
what a fix needs beside it, so testing goes on and the notes are handed over together.

A note is a folder, <state>/editbrain/bugs/<date time>/ (with EDITBRAIN_CONFIG set, as
the checks run, in that folder's bugs/), holding:

- note.md: what was typed; when; the version and system; the project, its version and
  the steps Undo and Redo would take; the panel that had the keys and what was chosen;
  what led up to it (trail.py: the commands run, the project's steps by their undo
  labels, what the shell said, errors), newest last; and the ends of shell.log and
  engine.log;
- screenshot.png: the window as it was when the note was asked for (before its box).
"""

import json
import os
import platform
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import controls as C
from . import errors
from . import trail
from .actions import Context, action

TRAIL = 60  # how much of what led up to it a note keeps
LOG_LINES = 80  # of each log's end


def folder():
    """Where the notes are kept: bugs/, beside the logs."""
    return os.path.join(os.path.dirname(errors.path()), "bugs")


def follow(p):
    """A project event into the trail: each step by its label (what Undo names it), or
    the project opened, closed or read again."""
    try:
        if p.reload or not p.updates_json:
            trail.did("step", f"project read whole: {p.path} (version {p.version})" if p.open else "no project open")  # not text
            return
        for u in json.loads(p.updates_json):
            trail.did("step", f"{u.get('label') or 'edit'} (version {u.get('version')})")
    except Exception as e:  # noqa: BLE001  (the trail is never why an event fails)
        trail.did("step", f"a project event not read: {e}")  # not text


def _tail(path, n=LOG_LINES):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 200_000))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError as e:
        return [f"(not read: {e})"]  # not text


def gather(shell):
    """What a note keeps of this moment, taken before its box shows: the picture, the
    trail, the project and what was chosen. Nothing here may fail the note: what can't be
    had is said in its place."""
    from . import about, requests
    got = {"when": time.time(), "trail": [i for i in trail.recent(TRAIL + 1) if "(help.note_bug)" not in i[2]][-TRAIL:], "shot": None}
    try:
        if shell.windows:
            got["shot"] = requests.grab(shell.windows[0])
    except Exception as e:  # noqa: BLE001
        got["shot_error"] = str(e)
    try:
        from editbrain.v1 import state_pb2 as st_pb
        p = shell.engine.query(project=st_pb.GetProject(header=True))
        got["project"] = {"open": p.open, "path": p.path, "version": p.version, "head": p.head, "undo": p.undo_label, "redo": p.redo_label,
                          "in_transaction": p.in_transaction}
    except Exception as e:  # noqa: BLE001
        got["project"] = {"error": str(e)}
    try:
        got["selection"] = requests.selection(Context(shell))
    except Exception as e:  # noqa: BLE001
        got["selection"] = {"error": str(e)}
    try:
        from . import shells
        got["face"] = shells.current(shell).title
    except Exception:  # noqa: BLE001
        got["face"] = None
    try:
        got["playing"] = bool(shell.playing)
    except Exception:  # noqa: BLE001
        got["playing"] = None
    got["hardware"] = hardware(shell)
    commit = about.build()
    got["version"] = about.VERSION + (f" ({commit})" if commit else "")
    return got


def hardware(shell):
    """What the machine is, for a note: [(what, text)], each line left out when it can't
    be had. The computer's model, processor, memory, the graphics card as the engine
    drives it, and the screens. Nothing of whose it is: no network name, no serial."""
    from editbrain import runtime
    out = []
    try:
        model = runtime.machine_model()
        if model:
            out.append(("Computer", model))  # not text
        cpu = runtime.processor()
        out.append(("Processor", (cpu or "not named") + f" ({os.cpu_count() or '?'} threads)"))  # not text
        mem = runtime.memory_bytes()
        if mem:
            out.append(("Memory", f"{round(mem / 1024 ** 3)} GB"))  # not text
    except Exception:  # noqa: BLE001
        pass
    try:
        gpu = shell.engine.status().render.gpu
        if gpu:
            try:
                video = ((shell.engine.analytics().get("results") or {}).get("gpu_memory")) or 0
            except Exception:  # noqa: BLE001
                video = 0
            out.append(("Graphics", gpu + (f"; {video / 1024 ** 3:.0f} GB video memory" if video else "")))  # not text
    except Exception:  # noqa: BLE001
        pass
    try:
        screens = []
        for sc in QtGui.QGuiApplication.screens():
            px = sc.size() * sc.devicePixelRatio()
            screens.append(f"{px.width()} × {px.height()} at {sc.refreshRate():.0f} Hz" + (f", scale {sc.devicePixelRatio() * 100:.0f}%" if sc.devicePixelRatio() != 1 else ""))
        if screens:
            out.append(("Screens", "; ".join(screens)))  # not text
    except Exception:  # noqa: BLE001
        pass
    return out


def text_of(note, got):
    """note.md's text."""
    first = (note.strip().splitlines() or ["(nothing typed)"])[0]  # not text
    p = got.get("project") or {}
    if p.get("error"):
        project = f"not read ({p['error']})"  # not text
    elif not p.get("open"):
        project = "none open"  # not text
    else:
        project = (f"{p['path']} (version {p['version']}, history step {p['head']}; Undo would take back "  # not text
                   f"{json.dumps(p['undo']) if p['undo'] else 'nothing'}, Redo would make {json.dumps(p['redo']) if p['redo'] else 'nothing'}"
                   + ("; a transaction open" if p.get("in_transaction") else "") + ")")
    sel = got.get("selection") or {}
    focused = sel.get("focused") if isinstance(sel, dict) else None
    out = [f"# Bug note: {first}", "", note.strip() or "(nothing typed)", "",  # not text
           f"- When: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(got['when']))}",
           f"- editbrain: {got.get('version', '?')}",
           f"- System: {platform.platform()}; Python {platform.python_version()}; Qt {QtCore.qVersion()}",
           *(f"- {what}: {text}" for what, text in got.get("hardware") or []),
           f"- Project: {project}",
           f"- Interface: {got.get('face') or 'not known'}",
           f"- The keys were in: {focused['kind'] + ' (' + str(focused['id']) + ')' if focused else 'no panel'}",
           f"- Playing: {({True: 'yes', False: 'no'}).get(got.get('playing'), 'not known')}",
           f"- Picture: {'screenshot.png' if got.get('shot_saved') else 'none (' + str(got.get('shot_error') or 'not taken') + ')'}",
           "", "## What led up to it", "",
           "Newest last. did: a command run (its name in brackets); step: the project changed (the label Undo shows); said: the status bar; error: one the shell did not expect.",
           "", "```", *(trail.lines(got["trail"]) or ["(nothing yet)"]), "```",
           "", "## Chosen", "", "```json", json.dumps(sel, indent=1, default=str), "```",
           "", f"## shell.log (its last {LOG_LINES} lines)", "", "```", *_tail(errors.path()), "```",
           "", f"## engine.log (its last {LOG_LINES} lines)", "", "```", *_tail(os.path.join(os.path.dirname(errors.path()), "engine.log")), "```", ""]
    return "\n".join(out)


def write(note, got):
    """The note's folder made and filled; its path."""
    base = os.path.join(folder(), time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(got["when"])))
    path, n = base, 1
    while os.path.exists(path):  # two in a second
        n += 1
        path = f"{base} ({n})"
    os.makedirs(path)
    shot = got.get("shot")
    if shot is not None and not shot.isNull():
        # Written on a thread (0.6 to 0.7 s for two screens' worth, which the shell stood
        # still for after Save note); `saving` is joined by a script.
        import threading
        image, to = shot.toImage(), os.path.join(path, "screenshot.png")
        got["shot_saved"] = True

        def save():
            if not image.save(to, "PNG"):
                from . import errors as _e
                _e.log(f"bug note: the picture could not be saved: {to}")
        got["saving"] = threading.Thread(target=save, name="bug note picture")
        got["saving"].start()
    with open(os.path.join(path, "note.md"), "w", encoding="utf-8") as f:
        f.write(text_of(note, got))
    return path


class NoteBox(QtWidgets.QDialog):
    """What went wrong, typed: Save note keeps it (Ctrl+Enter too), Cancel doesn't."""

    def __init__(self, shell):
        super().__init__(QtWidgets.QApplication.activeWindow())
        from . import help as H
        ctx = self.ctx = C.ShellCtx(shell)
        t = ctx.theme
        self.setWindowTitle(TX.tr("Note a bug"))
        pad = int(t.size("space_5"))
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(pad, pad, pad, pad)
        v.setSpacing(int(t.size("space_3")))
        head = QtWidgets.QLabel(TX.tr("What went wrong?"))
        head.setFont(t.font("heading"))
        v.addWidget(head)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setPlaceholderText(TX.tr("What you did, what you expected, and what happened instead"))
        self.text.setTabChangesFocus(True)
        self.text.setMinimumHeight(int(t.size("row_h")) * 5)
        H.tag(self.text, "help.note_bug")
        v.addWidget(self.text, 1)
        self.kept = QtWidgets.QLabel(TX.tr("Kept with it, on this machine: a picture of the window as it was, the last commands and edits, what is chosen, and the ends of both logs."))
        self.kept.setWordWrap(True)
        C.dim(self.kept)
        v.addWidget(self.kept)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(int(t.size("space_2")))
        row.addStretch(1)
        self.cancel = C.Button(ctx, TX.tr("Cancel"), kind="secondary", on_click=self.reject, key=False)
        row.addWidget(self.cancel)
        self.and_send = C.Button(ctx, TX.tr("Save and send…"), kind="secondary", on_click=self.save_and_send, key=False)
        self.and_send.setToolTip(TX.tr("Save the note, then see it as it would be sent: nothing goes until you say so there"))
        row.addWidget(self.and_send)
        self.save = C.Button(ctx, TX.tr("Save note"), kind="primary", on_click=self.accept, key=False)
        self.save.setToolTip(TX.tr("Save the note (Ctrl+Enter)"))
        H.tag(self.save, "help.note_bug")
        self.save.setDefault(True)
        row.addWidget(self.save)
        v.addLayout(row)
        for key in ("Ctrl+Return", "Ctrl+Enter"):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, self.accept)
        self.setMinimumWidth(int(t.size("space_5")) * 30)
        self.text.setFocus()
        self.send_after = False

    def save_and_send(self):
        self.send_after = True
        self.accept()


@action("help.note_bug", "Note a bug…")
def note_bug(ctx, text=None):
    """Write down something that went wrong, as it happens, and carry on: type what you
    did, what you expected and what happened, and Save note. Kept with your words, in a
    folder of its own under bugs/ beside the logs: a picture of the window as it was
    (taken before the box shows), the last commands run and edits made (by the names
    Undo shows), what was chosen, the interface in use, the project's version, and the ends of the shell's and
    the engine's logs. Help ▸ Open the bug notes folder shows them all. Nothing leaves
    this machine by this: Save and send…, or Help ▸ Send a bug note… later, shows the note
    as it would go and sends it only when told to. (A script gives `text`
    and no box shows; the note's folder is returned.)"""
    sh = ctx.shell
    got = gather(sh)
    scripted = text is not None
    send_after = False
    if text is None:
        box = NoteBox(sh)
        sh.note_box = box  # kept while it shows (checks find it here)
        ok = box.exec() == QtWidgets.QDialog.DialogCode.Accepted
        text = box.text.toPlainText()
        send_after = box.send_after
        sh.note_box = None
        box.deleteLater()  # gone, not left parented to the window for Python to collect
        if not ok:
            return None
    path = write(str(text), got)
    sh.note_saving = got.get("saving")  # the picture being written (checks wait for it here)
    if scripted and sh.note_saving is not None:
        sh.note_saving.join()  # a script finds the picture there when this returns
    sh.say(TX.tr("Bug note saved: {path}", path=path))
    if not scripted and send_after:
        _send_when_saved(sh, path)
    return path


def _send_when_saved(sh, path):
    """The Send box on the note once its picture is written, for the box to offer; the
    shell carries on meanwhile (a large screen's picture takes over a second)."""
    saving = getattr(sh, "note_saving", None)
    if saving is not None and saving.is_alive():
        QtCore.QTimer.singleShot(50, lambda: _send_when_saved(sh, path))
        return
    from . import bug_send
    bug_send.review(sh, path)


@action("help.bug_notes", "Open the bug notes folder")
def bug_notes(ctx):
    """The folder the bug notes are kept in (bugs/, beside the logs), in the desktop's
    file manager: a folder a note, named by when it was made, with note.md and
    screenshot.png in it."""
    os.makedirs(folder(), exist_ok=True)
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder()))
    return folder()
