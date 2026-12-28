"""Errors the shell did not expect: said in the window, in a notice that stays until it
is dismissed, and written with where they happened to the shell's log, shell.log beside
the engine's (~/.local/state/editbrain; with EDITBRAIN_CONFIG set, as the checks run, in
that folder). What the shell says (Shell.say) goes there too, a line each, so the log
reads as the session went. Past MOST bytes when the shell starts, the log is moved to
shell.log.1 and begun again."""

import datetime
import os
import sys
import threading
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import runtime
from editbrain import text as TX
from . import trail
from .actions import action

MOST = 5_000_000

_out = None


def path():
    """Where the shell's log is."""
    if os.environ.get("EDITBRAIN_CONFIG"):
        return os.path.join(os.environ["EDITBRAIN_CONFIG"], "shell.log")
    return os.path.join(runtime.state_home(), "editbrain", "shell.log")


def _file():
    global _out
    if _out is None:
        p = path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if os.path.exists(p) and os.path.getsize(p) > MOST:
                os.replace(p, p + ".1")
            _out = open(p, "a", buffering=1, encoding="utf-8")
        except OSError:
            _out = False
    return _out or None


def log(text):
    """A line (or lines: the rest indented under the first) in the log, timed; and in the
    trail of what was done lately (an error as its last line, which names it)."""
    error = text.startswith("error: ")
    trail.did("error" if error else "said", text.rstrip("\n").rsplit("\n", 1)[-1] if error else text.split("\n", 1)[0])
    f = _file()
    if f is None:
        return
    first, *rest = text.rstrip("\n").split("\n")
    try:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {first}\n" + "".join(f"    {r}\n" for r in rest))
    except OSError:
        pass


def where(tb):
    """Where an error happened, as the notice says it: the innermost place in the shell's
    own code (else the innermost of all)."""
    frames = traceback.extract_tb(tb)
    ours = [f for f in frames if "editbrain" in f.filename] or frames
    if not ours:
        return ""
    f = ours[-1]
    return f"{f.name} in {os.path.basename(f.filename)}:{f.lineno}"


class Relay(QtCore.QObject):
    """Errors in other threads, brought to the shell's own to be shown."""

    raised = QtCore.Signal(object, object)


class Notice(QtWidgets.QFrame):
    """The window's notice of an error: what it was and where, that it is in the log,
    Open the log and Dismiss. It stays until dismissed; the same error again counts up.
    A child window of the main window's, as the tips are, so it shows over the
    monitors' pictures."""

    def __init__(self, win):
        super().__init__(win)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
        self.setFrameShape(QtWidgets.QFrame.Shape.Box)
        self.setAutoFillBackground(True)
        self.setObjectName("errorNotice")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        self.title = QtWidgets.QLabel(TX.tr("Something went wrong"))
        f = self.title.font()
        f.setBold(True)
        self.title.setFont(f)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.text.setMaximumWidth(520)
        lay.addWidget(self.title)
        lay.addWidget(self.text)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.note_button = QtWidgets.QPushButton(TX.tr("Note it as a bug…"))
        self.note_button.setToolTip(TX.tr("A bug note of this error, with what led up to it: saved here, and sent only if you say so"))
        self.note_button.clicked.connect(self.note_it)
        row.addWidget(self.note_button)
        self.open_button = QtWidgets.QPushButton(TX.tr("Open the log"))
        self.open_button.clicked.connect(open_log)
        self.dismiss_button = QtWidgets.QPushButton(TX.tr("Dismiss"))
        self.dismiss_button.clicked.connect(self.hide)
        row.addWidget(self.open_button)
        row.addWidget(self.dismiss_button)
        lay.addLayout(row)
        self.said, self.times = None, 0
        self.hide()

    def note_it(self):
        """Help ▸ Note a bug…, on this error (it is in the trail the note keeps)."""
        from . import actions as A
        sh = getattr(self.parentWidget(), "shell", None) or getattr(self, "shell", None)
        self.hide()
        if sh is not None:
            A.run(A.Context(sh, sh.focused_panel()), "help.note_bug")

    def colour(self, theme):
        c = theme.color("error")
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.WindowText, c)
        self.setPalette(pal)
        self.title.setStyleSheet(f"color: {c.name()}")

    def show_error(self, said):
        self.times = self.times + 1 if self.isVisible() and said == self.said else 1
        self.said = said
        self.text.setText(said + ("\n" + TX.tr("({n} times)", n=self.times) if self.times > 1 else "") + "\n" + TX.tr("Written to {path}.", path=path()))
        self.adjustSize()
        win = self.parentWidget()
        self.move(max(0, win.width() - self.width() - 16), max(0, win.height() - self.height() - 40))
        self.raise_()
        self.show()


def open_log():
    """The shell's log in the desktop's text editor."""
    _file()
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path()))


def install(shell):
    """Every error not caught, from here on: logged with its traceback, printed, and
    shown in the main window's notice."""
    relay = Relay(shell.windows[0] if shell.windows else None)
    relay.raised.connect(lambda value, tb: show(shell, value, tb))
    shell.error_relay = relay
    before = sys.excepthook

    def hook(kind, value, tb):
        if issubclass(kind, KeyboardInterrupt):
            return before(kind, value, tb)
        text = "".join(traceback.format_exception(kind, value, tb))
        sys.stderr.write(text)
        log("error: " + text)
        if threading.current_thread() is threading.main_thread():
            show(shell, value, tb)
        else:
            relay.raised.emit(value, tb)

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


def show(shell, value, tb):
    """An error in the main window's notice, and the status bar."""
    try:
        said = f"{type(value).__name__}: {value}" + (f" ({where(tb)})" if where(tb) else "")
        win = shell.windows[0] if shell.windows else None
        if win is None:
            return
        if getattr(win, "notice", None) is None:
            win.notice = Notice(win)
            win.notice.shell = shell
            win.notice.colour(shell.theme)
        win.notice.show_error(said)
        win.statusBar().showMessage(TX.tr("Something went wrong: {said}", said=said), 10_000)
    except Exception:  # noqa: BLE001  (showing it went wrong too: it is logged)
        pass


@action("help.shell_log", "Open the shell log")
def help_shell_log(ctx):
    """The shell's log (shell.log, beside the engine's) in the desktop's text editor:
    every error the shell did not expect, with where it happened, and what it said."""
    open_log()
