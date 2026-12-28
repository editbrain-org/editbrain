"""The default editbrain interface.

    PYTHONPATH=python:python/editbrain_api .venv/bin/python -m editbrain_shell
    PYTHONPATH=python:python/editbrain_api .venv/bin/python -m editbrain_shell check my_panel.py
"""

import argparse
import os
import signal
import sys
import time

# NVIDIA's OpenGL busy-waits for the screen's refresh unless told to sleep: the two monitor
# viewers' threads each kept a core at 91% doing nothing (a TITAN
# RTX; about 9% each sleeping, with playback missing no more refreshes). Read when the
# driver loads, so before anything here makes a GL context; one set by hand is kept.
os.environ.setdefault("__GL_YIELD", "USLEEP")

# What is printed never raises (no console; Windows' code page lacking "▸"): the panel
# checker's lines are read by whoever ran it, in the encoding it expects; the interface's
# own go to a log, as UTF-8.
from editbrain import runtime as _runtime

_runtime.plain_output(utf8=sys.argv[1:2] != ["check"])

from editbrain_shell import starting as _starting  # before Qt: when this process began, for the start's times

from PySide6 import QtCore, QtWidgets

from editbrain import runtime
from editbrain.client import Engine

from . import errors
from . import watchdog
from .shell import SCALE, SCALE_ENV, Shell, desktop_scale
from .theme import Theme


def dark(app):
    """The built-in theme, before the shell reads the one chosen."""
    Theme().apply(app)


def main():
    if sys.argv[1:2] == ["check"]:
        from .check import main as check
        sys.exit(check(sys.argv[2:]))
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--default", action="store_true", help="the default interface, as first installed, one's own kept as it is")
    a = ap.parse_args()
    from .interface import DEFAULT_ENV
    if a.default:
        os.environ[DEFAULT_ENV] = "1"  # kept through a restart (relaunch keeps the environment)
    try:
        engine = Engine(a.socket)
    except OSError as e:
        sys.exit(f"editbrain: no engine to talk to ({e}); start editbrain-engine first")
    from . import waits
    waits.watch(engine)  # each slow wait on it written down, to be ranked (waits.py)
    # The language (docs/text.md), before any text of the interface is made.
    from editbrain import text as _text
    why = _text.set_language(engine.preferences("language").get("language"))
    if why:
        print(f"shell: {why}; in English", flush=True)
    # The engine draws into the monitors by X11 window id (docs/engine.md: Wayland needs
    # a route of its own), so on a Wayland desktop Qt runs on XWayland, whatever the
    # desktop's QT_QPA_PLATFORM says (Omarchy: "wayland;xcb", which picks Wayland).
    if os.environ.get("WAYLAND_DISPLAY"):
        if not os.environ.get("DISPLAY"):
            sys.exit("editbrain: the shell needs XWayland on a Wayland desktop (no DISPLAY)")
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    # The interface's size ("shell.scale", else the desktop's), which Qt takes at start
    # only; a QT_SCALE_FACTOR of the user's own is left as it is.
    if SCALE_ENV in os.environ or "QT_SCALE_FACTOR" not in os.environ:
        scale = (None if os.environ.get(DEFAULT_ENV) == "1" else engine.preferences(SCALE).get(SCALE)) or desktop_scale()
        scale = round(scale) if isinstance(scale, (int, float)) and 100 <= scale <= 300 else 100
        os.environ[SCALE_ENV] = str(scale)
        os.environ["QT_SCALE_FACTOR"] = str(scale / 100)
        if scale != 100:
            print(f"shell: the interface at {scale}%", flush=True)
    # Named for the window manager: the windows' class is "editbrain" (not "__main__.py"),
    # which window rules go by (README: Running it). A shell on an engine of its own (a
    # check's: EDITBRAIN_SOCKET set, as scripts/editbrain counts it not the user's) is
    # "editbrain-checks", so its windows can be kept off the user's workspace.
    # Up before anything of the shell's is: the start-up notice, a process of its own, so
    # it shows and turns whatever this one is doing (busy_notice.py). After the size is
    # known, which it is drawn at.
    from . import busy_notice
    _starting.mark("launch and engine")  # not text
    busy_notice.begin()
    app = QtWidgets.QApplication(["editbrain-checks" if os.environ.get("EDITBRAIN_SOCKET") else "editbrain"])
    _starting.mark("imports")
    from . import hyprland
    hyprland.note_others()  # before any window of its own: those there are another shell's
    dark(app)
    # EDITBRAIN_START_PROFILE=<file>: where the shell's own thread was while starting,
    # looked at 20 times a second until it is ready, counted and written there.
    prof_to = os.environ.pop("EDITBRAIN_START_PROFILE", "")
    if prof_to:
        _starting.sample(prof_to)
    shell = Shell(engine)
    _starting.mark("the rest of the shell")  # not text
    errors.install(shell)
    errors.log("shell: started")
    # A crash (a segfault in Qt) leaves every thread's Python stack in crash.log beside
    # shell.log: the core dump has only C frames (one in the main thread,
    # nothing to say which Python line called it).
    import faulthandler
    os.makedirs(os.path.dirname(errors.path()), exist_ok=True)
    crash = open(os.path.join(os.path.dirname(errors.path()), "crash.log"), "a")
    faulthandler.enable(file=crash, all_threads=True)
    shell.crash_log = crash  # kept open for as long as the shell runs
    # For the checks only: each start of this shell, a new size's too, written where the
    # check says, so it can end exactly these (m7_shell_check.ShellProcess: on Windows a
    # start again is a new process, started by one that then exits).
    pids = os.environ.get("EDITBRAIN_CHECK_SHELL_PIDS")
    if pids:
        with open(pids, "a", encoding="utf-8") as f:
            f.write(f"{os.getpid()} {runtime.started_at(os.getpid())}\n")
    # A new size starts the shell again: this process gone, a new one in its place.
    shell.relaunch = lambda: runtime.exec_again([sys.executable, "-m", "editbrain_shell", *sys.argv[1:]])
    # Ctrl+C or a kill: save and let the engine go, as closing the main window does.
    # From the event loop, never in the handler itself: a signal can land while this thread
    # is inside an engine call, holding the connection's lock that quit's own calls need.
    # Asked to quit wins over starting again at a new size: said at once, so a quit landing
    # after the loop has ended (a new size's quit just before it) still stops the start.
    def leave(*_):
        shell.quit_asked = True
        shell.relaunching = False
        QtCore.QTimer.singleShot(0, shell.quit)
    signal.signal(signal.SIGINT, leave)
    signal.signal(signal.SIGTERM, leave)
    if hasattr(signal, "SIGBREAK"):  # Windows, which has no SIGTERM: Ctrl+Break to its group
        signal.signal(signal.SIGBREAK, leave)
    if hasattr(signal, "SIGUSR1"):  # not on Windows
        signal.signal(signal.SIGUSR1, lambda *_: watchdog.profile_for(watchdog.PROFILE_SECS, "asked (USR1)"))
    shell.watchdog = watchdog.Watchdog(shell=shell)
    tick = QtCore.QTimer(interval=200)  # lets Python's signal handlers run
    tick.timeout.connect(lambda: None)
    tick.start()
    code = app.exec()
    # For the checks only (ui_scale_check): a pause between the loop's end and starting
    # again, said, so a quit can be made to land there every time.
    pause = os.environ.get("EDITBRAIN_CHECK_RELAUNCH_PAUSE_MS")
    if shell.relaunching and pause:
        print(f"shell: starting again in {pause} ms", flush=True)
        time.sleep(int(pause) / 1000)
    if shell.relaunching and not shell.quit_asked:
        engine.close()
        shell.relaunch()
    sys.exit(code)


if __name__ == "__main__":
    main()
