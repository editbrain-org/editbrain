"""Help ▸ Check for updates…: whether a newer editbrain is out, asked only when chosen.

It fetches one small file from editbrain.org (latest.json, which the release script
writes: the newest version, its date, a link to its notes), sends nothing about this
machine, and says either that this is the newest or what is out, with its release page
to open. Nothing is asked by itself, and nothing is downloaded or installed: a release is
taken from its page (docs/releases.md)."""

import json
import os
import re
import threading
import urllib.request

from PySide6 import QtCore, QtGui

from . import about
from .actions import action

URL = "https://editbrain.org/latest.json"
URL_ENV = "EDITBRAIN_UPDATES_URL"  # a check's own copy of the file
# A release's page is opened only where releases are: the file can't send anyone elsewhere.
PAGES = ("https://github.com/editbrain-org/editbrain/", "https://editbrain.org/")
VERSION = re.compile(r"\d+(\.\d+){1,3}")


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
        raise ValueError("what came back is not a release's file")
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
        return f"This is the newest editbrain: {mine}.", False
    if parts(found["version"]) < parts(mine):
        return f"This editbrain ({mine}) is newer than the newest release ({found['version']}).", False
    out = f"editbrain {found['version']} is out" + (f" ({found['date']})" if found["date"] else "") + f". This is {mine}."
    return f"{out}\n\nIt is downloaded from its release page. Nothing is downloaded or installed from here.", True


def open_page(url):
    QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))


@action("help.check_updates", "Check for updates…")
def help_check_updates(ctx):
    """Asks editbrain.org whether a newer editbrain is out, and says either that this is
    the newest or which version is, with its release page to open. It asks only when
    chosen, sends nothing about this machine, and downloads and installs nothing: a newer
    release is taken from its page."""
    sh = ctx.shell
    if getattr(sh, "update_check", None) is not None:
        return
    got = {}

    def ask():
        try:
            got["found"] = fetch()
        except (OSError, ValueError) as e:
            got["error"] = str(getattr(e, "reason", None) or e)

    sh.say("Asking editbrain.org for the newest release…")
    thread = threading.Thread(target=ask, name="update check", daemon=True)
    timer = QtCore.QTimer(sh.windows[0] if sh.windows else None)
    sh.update_check = timer

    def look():
        if thread.is_alive():
            return
        timer.stop()
        timer.deleteLater()
        sh.update_check = None
        if "error" in got:
            sh.tell(f"editbrain.org could not be asked for the newest release ({got['error']}).")
            return
        text, newer = words(got["found"])
        if not newer or not got["found"]["notes"]:
            sh.tell(text)
        elif sh.ask(text, {"page": "Open its release page"}, default="page") == "page":
            open_page(got["found"]["notes"])

    timer.timeout.connect(look)
    thread.start()
    timer.start(100)
