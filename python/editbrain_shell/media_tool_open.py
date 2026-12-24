"""File ▸ Media tool: editbrain-media-tool (docs/media-tool.md) started from inside
editbrain, as a program of its own beside it. It has its own engine on its own socket, so
seeing and moving media there never waits on this one. Its Work tab's jobs step aside
while editbrain is open, and say so."""

import os
import sys

from PySide6 import QtCore

from editbrain import runtime
from editbrain import text as TX

from .actions import action

PYTHON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # where editbrain_media_tool is


def tool_socket():
    return os.path.join(runtime.runtime_dir(), "editbrain", "media-tool.sock")


def is_open():
    """Whether the media tool is running: its engine answers on its socket."""
    try:
        runtime.connect(tool_socket()).close()
    except OSError:
        return False
    return True


def start():
    """The media tool as its own process, left running when editbrain quits."""
    env = QtCore.QProcessEnvironment.systemEnvironment()
    env.insert("PYTHONPATH", os.pathsep.join([PYTHON_DIR, os.path.join(PYTHON_DIR, "editbrain_api")]))
    # Its own engine and settings, not a check's or this shell's.
    env.remove("EDITBRAIN_SOCKET")
    p = QtCore.QProcess()
    p.setProgram(sys.executable)
    p.setArguments(["-m", "editbrain_media_tool"])
    p.setWorkingDirectory(os.path.dirname(PYTHON_DIR))
    p.setProcessEnvironment(env)
    ok = p.startDetached()
    return bool(ok[0] if isinstance(ok, tuple) else ok)


@action("media_tool.open", "Open the media tool")
def open_tool(ctx):
    """Start editbrain-media-tool beside editbrain: every library's media seen, played and
    moved between drives and libraries. Its Work tab's jobs (transcribing, faces and
    proxies for a whole library) wait while editbrain is open."""
    if is_open():
        ctx.shell.say(TX.tr("The media tool is open already"))
        return False
    if not start():
        raise RuntimeError(TX.tr("the media tool couldn't be started"))
    ctx.shell.say(TX.tr("Starting the media tool"))
    return True
