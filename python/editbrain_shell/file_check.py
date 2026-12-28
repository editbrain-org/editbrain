"""Check files: whether a library's media is where the library keeps it, looked at when
asked and not before.

The engine looks (CheckFiles: a folder at a time, on a thread of its own, with a pause
after each folder and none while anything plays) and keeps what it found on this machine;
this is what the shell shows of it. The Project media tab lists the project's files
from the catalogs, and shows what the last check found, with when it was made. **Check
files** there (`media.check_files`) asks for a new one; the activity indicator says how
far it has got ("Checking files 12 of 340"), and it can be stopped.
"""

import os
import time

from PySide6 import QtCore

from editbrain import text as TX
from .actions import action

FOLLOW_MS = 200  # how often a check that is going is asked how far it has got


def last(engine, library):
    """What the last check of `library` (its id) found, or None if it was never checked
    here: {"at", "files", "folders", "missing": {media key}}."""
    try:
        got = engine.file_check(library)["last"]
    except Exception:  # noqa: BLE001
        return None
    if got is None:
        return None
    got["missing"] = set(got.get("missing") or [])
    return got


def when_words(at, now=None):
    """"today 11:52", "yesterday 18:03", "Nov 12": when a check was made."""
    now = now if now is not None else time.time()
    t, n = time.localtime(at), time.localtime(now)
    if (t.tm_year, t.tm_yday) == (n.tm_year, n.tm_yday):
        return time.strftime("today %H:%M", t)
    y = time.localtime(now - 86400)
    if (t.tm_year, t.tm_yday) == (y.tm_year, y.tm_yday):
        return time.strftime("yesterday %H:%M", t)
    return time.strftime("%b %-d" if os.name != "nt" else "%b %d", t)


def words(found):
    """What the Project media tab says of a library's files: the last check, or that none was made."""
    if found is None:
        return TX.tr("Files not checked on this machine")
    n = len(found["missing"])
    v = {"files": f"{found.get('files', 0):,}", "when": when_words(found["at"])}
    return TX.tr("{files} files checked {when}: {missing} missing", missing=f"{n:,}", **v) if n else TX.tr("{files} files checked {when}: all there", **v)


class Checks(QtCore.QObject):
    """The engine's check of files as the shell follows it: one library at a time."""

    changed = QtCore.Signal()  # how far it has got, or that it ended: read `going`, `last(engine, library)`

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.ended = None  # the last check that ended
        self.going = None  # {"library", "name", "done", "total", "missing"} while one runs
        self.timer = QtCore.QTimer(self, interval=FOLLOW_MS)
        self.timer.timeout.connect(self.follow)

    def busy(self, library=None):
        return self.going is not None and (library is None or self.going["library"] == library)

    def stop(self):
        self.shell.engine.check_files(stop=True)

    def start(self, parts):
        """Check the library whose parts (ids or folders) `parts` are, unless a check is
        already going. True if it started."""
        if self.going is not None or not self.shell.engine.check_files(parts)["started"]:
            return False
        self.ended = None
        self.timer.start()
        self.follow()
        return True

    def follow(self):
        """How far the engine's check has got; once it has ended, what it found."""
        try:
            got = self.shell.engine.file_check()
        except Exception:  # noqa: BLE001  (the engine gone)
            got = {"going": None, "ended": None}
        was = self.going
        self.going = got["going"]
        if self.going is None:
            self.timer.stop()
            self.ended = got["ended"]
            if was is not None:  # just ended: the Project media tab shows what it found
                from . import project_media
                project_media.refresh(self.shell)
        self.changed.emit()


def of(shell):
    """The shell's Checks (made when first wanted, on the shell's thread)."""
    got = getattr(shell, "file_checks", None)
    if got is None:
        got = shell.file_checks = Checks(shell)
    return got


def activity(shell):
    """For the activity indicator: (short phrase, tip line), or None when no check runs."""
    c = getattr(shell, "file_checks", None)
    g = c.going if c is not None else None
    if not g:
        return None
    if not g["total"]:
        return TX.tr("Checking files"), TX.tr("Check files: listing {name}'s media", name=g['name'])
    v = {"done": f"{g['done']:,}", "total": f"{g['total']:,}"}
    return (TX.tr("Checking files {done} of {total}", **v),
            TX.tr("Check files: {done} of {total} folders of {name} looked in; {missing} missing so far", name=g["name"], missing=f"{g['missing']:,}", **v) if g["missing"]
            else TX.tr("Check files: {done} of {total} folders of {name} looked in", name=g["name"], **v))


@action("media.check_files", "Check files")
def check_files(ctx, library="", stop=False):
    """Look whether the media of a library is where the library keeps it: the open
    project's own (or `library`, an id). Each folder the media is in is listed once, in the
    background, with a pause after each and none while playing; the activity indicator
    shows how far it has got. What it finds is kept on this machine and shown on the
    Project media tab (a file not found has its name in the warning color), with when it
    was made. Run while a check is going (or with `stop`), it stops that check."""
    from . import faces as F
    checks = of(ctx.shell)
    if checks.busy():
        checks.stop()
        ctx.shell.say(TX.tr("Check files: stopping"))
        return False
    if stop:
        return False
    parts = [library] if library else F.chosen_libraries(ctx)
    if not parts:
        raise RuntimeError(TX.tr("open a project with a library first"))
    return checks.start(parts)
