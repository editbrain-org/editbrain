"""Whether a newer editbrain is out: Help ▸ Check for updates…, and the same asked once
as editbrain starts (Settings ▸ General ▸ Check for updates at start, on unless turned
off).

It fetches one small file from editbrain.org (latest.json, which the release script
writes: the newest version, its date, a link to its notes), sends nothing about this
machine, and says either that this is the newest or what is out, with its release page
to open. Nothing is downloaded or installed: a release is taken from its page
(docs/releases.md). At start it speaks only when a newer one is out: asked the first
time a version is seen, said in the status bar after that."""

import json
import os
import re
import threading
import urllib.request

from PySide6 import QtCore, QtGui

from editbrain import text as TX
from . import about
from .actions import action

URL = "https://editbrain.org/latest.json"
URL_ENV = "EDITBRAIN_UPDATES_URL"  # a check's own copy of the file
# A release's page is opened only where releases are: the file can't send anyone elsewhere.
PAGES = ("https://github.com/editbrain-org/editbrain/", "https://editbrain.org/")
VERSION = re.compile(r"\d+(\.\d+){1,3}")
AT_START = "shell.update_check"  # preference: asked as editbrain starts (on unless False)
TOLD = "shell.update_told"  # kept: the newest release already asked about at a start
START_AFTER_MS = 3000  # after the windows and the project are up


def parts(version):
    return tuple(int(n) for n in version.split("."))


def read(text):
    """What the file says: {"version", "date", "notes"}, the date and the link "" when
    they are not as a release writes them. ValueError when it is not the file."""
    try:
        got = json.loads(text)
    except ValueError:
        got = None
    if not isinstance(got, dict) or not VERSION.fullmatch(str(got.get("version", ""))):
        raise ValueError(TX.tr("what came back is not a release's file"))
    date, notes = str(got.get("date", "")), str(got.get("notes", ""))
    return {"version": got["version"],
            "date": date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else "",
            "notes": notes if notes.startswith(PAGES) and " " not in notes else ""}


def fetch(timeout=10):
    """The newest release, asked of the website: read()'s answer. OSError or ValueError
    when it can't be had. The request names no version and nothing of this machine."""
    req = urllib.request.Request(os.environ.get(URL_ENV) or URL, headers={"User-Agent": "editbrain"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return read(r.read(65536).decode("utf-8", "replace"))


def words(found, mine=about.VERSION):
    """What is said for the newest release `found` (read()'s answer): (text, whether a
    newer one is out)."""
    if parts(found["version"]) == parts(mine):
        return TX.tr("This is the newest editbrain: {mine}.", mine=mine), False
    if parts(found["version"]) < parts(mine):
        return TX.tr("This editbrain ({mine}) is newer than the newest release ({version}).", mine=mine, version=found['version']), False
    if found["date"]:
        return TX.tr("editbrain {version} is out ({date}). This is {mine}.\n\nIt is downloaded from its release page. Nothing is downloaded or installed from here.",
                     version=found['version'], date=found['date'], mine=mine), True
    return TX.tr("editbrain {version} is out. This is {mine}.\n\nIt is downloaded from its release page. Nothing is downloaded or installed from here.", version=found['version'], mine=mine), True


def open_page(url):
    QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))


def ask_website(sh, done):
    """fetch() on a thread: `done(found, error)` called on the interface's thread with
    read()'s answer or why it could not be had. False when one is already going."""
    if getattr(sh, "update_check", None) is not None:
        return False
    got = {}

    def ask():
        try:
            got["found"] = fetch()
        except (OSError, ValueError) as e:
            got["error"] = str(getattr(e, "reason", None) or e)

    thread = threading.Thread(target=ask, name="update check", daemon=True)
    timer = QtCore.QTimer(sh.windows[0] if sh.windows else None)
    sh.update_check = timer

    def look():
        if thread.is_alive():
            return
        timer.stop()
        timer.deleteLater()
        sh.update_check = None
        done(got.get("found"), got.get("error"))

    timer.timeout.connect(look)
    thread.start()
    timer.start(100)
    return True


def offer(sh, found, text):
    """A newer release said, with its page to open where the file gave one."""
    if not found["notes"]:
        sh.tell(text)
    elif sh.ask(text, {"page": "Open its release page"}, default="page") == "page":
        open_page(found["notes"])


@action("help.check_updates", "Check for updates…")
def help_check_updates(ctx):
    """Asks editbrain.org whether a newer editbrain is out, and says either that this is
    the newest or which version is, with its release page to open. It sends nothing about
    this machine, and downloads and installs nothing: a newer release is taken from its
    page. The same is asked once as editbrain starts unless Settings ▸ General ▸ Check
    for updates at start is off."""
    sh = ctx.shell

    def done(found, error):
        if error is not None:
            sh.tell(f"editbrain.org could not be asked for the newest release ({error}).")
            return
        text, newer = words(found)
        if newer:
            offer(sh, found, text)
        else:
            sh.tell(text)

    if ask_website(sh, done):
        sh.say(TX.tr("Asking editbrain.org for the newest release…"))


def at_start(sh):
    """As editbrain starts, where the setting has it: the website asked once. Nothing is
    said unless a newer release is out (a machine that is not online starts as it always
    has). A release seen for the first time is asked about, with its page to open; one
    already asked about is said in the status bar."""
    try:
        got = {**sh.engine.preferences(AT_START), **sh.engine.preferences(TOLD)}
    except Exception:  # noqa: BLE001  (the engine gone: nothing to ask for)
        return False
    if got.get(AT_START) is False:
        return False

    def done(found, error):
        if error is not None:
            return
        text, newer = words(found)
        if not newer:
            return
        if got.get(TOLD) == found["version"]:
            sh.say(TX.tr("editbrain {version} is out (Help ▸ Check for updates…)", version=found['version']))
            return
        try:
            sh.engine.set_preference(TOLD, found["version"])
        except Exception:  # noqa: BLE001
            pass
        offer(sh, found, TX.tr("{text}\n\nSettings ▸ General ▸ Check for updates at start turns this off.", text=text))

    return ask_website(sh, done)
