"""Sending a bug note: Help ▸ Send a bug note… (and Save and send… in Note a bug).

A note (bug_notes.py) stays on the machine it was made on until someone sends it. Sending
is never done by itself: the note is cleaned, shown whole in a box where it can be
changed, and goes only when a button there is pressed.

Cleaned (`clean`): the project's name and folder, the home folder, the login and the
machine's name are replaced; every other path is cut to `<path>` and its extension (but
editbrain's own files, which a traceback names, keep their place in the source); the
names of the clips, sequences and bins on screen are replaced by `<name 1>`, `<name 2>`….
The picture of the window is left out unless Send the picture too is switched on: it shows the footage.

Two ways to send:

- **Send to editbrain** posts it to the relay at editbrain.org (services/bug-relay), which
  files it where only the project reads it. No account is needed. An email address may be
  given, for a question back and the link to its public issue. From the note the relay
  drafts a description of the problem with names, paths, the log and the picture left
  out, which the project may put on the public issue list (docs/bug-notes.md).
- **Open a GitHub issue** opens the browser on a new issue in the public repository with
  the text filled in (as much as an address holds; all of it is put on the clipboard), for
  someone with an account there. What is filed that way anyone can read.

**Save as a file…** writes the cleaned note (and the picture, if that is switched on) as a .zip, to send
some other way.

A note of an error editbrain caught itself has a fingerprint (`fingerprint`: what the
error was and where in the source). The relay is asked whether it knows it, and the box
says how many have sent the same.

A production turns sending off for its project in Settings ▸ Project (`STAY`): the box
then only saves a file.
"""

import base64
import hashlib
import io
import json
import os
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import about, bug_notes
from . import controls as C
from .actions import action

RELAY = "https://editbrain.org/bug-notes"  # the relay: POST a note, GET ?fingerprint=…
ISSUES = "https://github.com/editbrain-org/editbrain/issues"
STAY = "editbrain.bug_notes_stay"  # on the project: its bug notes are not sent from editbrain
SENT = "sent.json"  # in a note's folder once it has gone: how and when
MOST_TEXT = 200_000  # of a note sent, in characters
MOST_PICTURE = 6 << 20  # of its picture, in bytes: a bigger one is left out, said
ISSUE_BODY = 5500  # of an issue's text in the address: browsers and GitHub cut longer ones
TIMEOUT = 20


def relay():
    """Where notes are posted (EDITBRAIN_BUG_RELAY names another: the checks' own)."""
    return os.environ.get("EDITBRAIN_BUG_RELAY") or RELAY


# Cleaning.

# A path: from a slash (or ~/, or a drive letter) through its folders, which may have spaces
# in their names, to a last part that has none. Not a slash inside a word or a number
# ("0/1", "and/or"), nor one with a space after it.
_PART = r"[^/\\\n\"'`<>|*?]+"
_LAST = r"[^\s/\\\"'`:,;()\[\]{}<>|*?]*"
UNIX_PATH = re.compile(rf"(?<![\w.<>/:-])~?/(?=[^\s/])(?:{_PART}/)+{_LAST}")
WINDOWS_PATH = re.compile(rf"(?<![\w])[A-Za-z]:\\(?=[^\s\\])(?:{_PART}\\)*{_LAST}")


def _cut(m):
    """A path cut to what kind of file it is."""
    ext = os.path.splitext(m.group(0).rstrip("/\\"))[1]
    return "<path>" + (ext if re.fullmatch(r"\.[A-Za-z0-9]{1,8}", ext) else "")


def names_on_screen(shell):
    """The names a note may hold that are the production's: the clips, sequences and bins
    the open bins and the timeline show, and what the monitors hold. Longest first."""
    names = set()
    for h in list(getattr(shell, "widgets", {}).values()):
        inst = getattr(h, "instance", None)
        if inst is None:
            continue
        try:
            for r in (getattr(inst, "by_id", None) or {}).values():  # a bin's rows
                names.add(r.get("name") or "")
            for o in (getattr(inst, "objects", None) or {}).values():  # the bins' tree
                names.add((o.get("props") or {}).get("editbrain.name") or "")
            if isinstance(getattr(inst, "names", None), dict):  # the timeline's clips
                names.update(str(n) for n in inst.names.values())
            title = h.panel.get("title") if isinstance(getattr(h, "panel", None), dict) else ""
            if h.panel.get("kind") in ("bin", "monitor", "timeline") and "·" in (title or ""):
                names.add(title.split("·", 1)[1].strip())
        except Exception:  # noqa: BLE001  (a panel going)
            continue
    return sorted((n for n in names if len(n.strip()) >= 3), key=len, reverse=True)


def clean(text, project="", names=()):
    """`text` with what is the production's or the person's taken out (see the top)."""
    out = text
    if project:
        stem = os.path.splitext(os.path.basename(project))[0]
        for was in (project, os.path.splitext(project)[0] + " Bins", os.path.dirname(project)):  # not text
            if was and was not in ("/", ""):
                out = out.replace(was, "<project>")
        if len(stem) >= 3:
            out = re.sub(rf"(?<![\w]){re.escape(stem)}(?![\w])", "<project>", out)
    out = out.replace(about.REPO + os.sep, "editbrain" + os.sep).replace(about.REPO, "editbrain")
    home = os.path.expanduser("~")
    if home and home != "/":
        out = out.replace(home, "~")
    out = UNIX_PATH.sub(_cut, out)
    out = WINDOWS_PATH.sub(_cut, out)
    for k, n in enumerate(names):
        out = re.sub(rf"(?<![\w]){re.escape(n)}(?![\w])", f"<name {k + 1}>", out)
    for was, now in ((os.environ.get("USER") or os.environ.get("USERNAME") or "", "<user>"), (socket.gethostname(), "<machine>")):
        if len(was) >= 3:
            out = re.sub(rf"(?<![\w]){re.escape(was)}(?![\w])", now, out)
    return out[:MOST_TEXT]


def fingerprint(text):
    """What an error editbrain caught is told from another by: the first "Kind: what
    (file line, in function)" a note holds, numbers and quoted names aside; "" for a note
    of no caught error."""
    found = re.findall(r"error\s+([A-Z][A-Za-z]*(?:Error|Exception)): ([^\n]*)", text)
    if not found:
        return ""
    kind, what = found[-1]  # the last before the note was made
    said = re.sub(r"\(×\d+\)\s*$", "", what).strip()
    said = re.sub(r"\d+|'[^']*'|\"[^\"]*\"|<[^>]*>", "#", said)
    return hashlib.sha1(f"{kind}|{said}".encode()).hexdigest()[:12]


def title_of(text):
    first = next((ln for ln in text.splitlines() if ln.startswith("# Bug note: ")), "# Bug note: (nothing typed)")
    return first[len("# Bug note: "):].strip()[:120]


def read(folder):
    """A saved note: (its text, its picture's path or None)."""
    with open(os.path.join(folder, "note.md"), encoding="utf-8") as f:
        text = f.read()
    shot = os.path.join(folder, "screenshot.png")
    return text, shot if os.path.isfile(shot) else None


def zipped(text, picture=None):
    """The note as a .zip's bytes: note.md, and screenshot.png if a picture is given."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("note.md", text)
        if picture:
            z.write(picture, "screenshot.png")
    return buf.getvalue()


def issue_address(text):
    """The address of a new issue with the note's title and text filled in; the text cut
    (and saying so) where an address can't hold it."""
    body = text if len(text) <= ISSUE_BODY else text[:ISSUE_BODY] + "\n\n(The rest of the note is on the clipboard: paste it here.)"  # not text
    return ISSUES + "/new?" + urllib.parse.urlencode({"title": title_of(text), "body": body})


def post(text, picture=None, email=""):
    """The note posted to the relay; its answer ({"ok", "known", "said"}). Raises OSError
    or ValueError with why it didn't go."""
    body = {"version": about.VERSION, "build": about.build() or "", "title": title_of(text), "text": text[:MOST_TEXT],
            "fingerprint": fingerprint(text), "email": email.strip()[:200]}
    if picture and os.path.getsize(picture) <= MOST_PICTURE:
        with open(picture, "rb") as f:
            body["picture"] = base64.b64encode(f.read()).decode("ascii")
    req = urllib.request.Request(relay(), data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": f"editbrain/{about.VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            got = json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as ex:  # refused: its own words, if it gave any
        try:
            got = json.loads(ex.read().decode("utf-8", "replace") or "{}")
        except ValueError:
            got = {}
        if not (isinstance(got, dict) and got.get("said")):
            raise ValueError(TX.tr("the relay answered {code}", code=ex.code)) from None
    if not isinstance(got, dict) or not got.get("ok"):
        raise ValueError((got or {}).get("said") or TX.tr("the relay did not take it"))
    return got


def known(print_):
    """How many notes the relay has of this fingerprint (0 for none, or for none asked)."""
    if not print_:
        return 0
    req = urllib.request.Request(relay() + "?" + urllib.parse.urlencode({"fingerprint": print_}), headers={"User-Agent": f"editbrain/{about.VERSION}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        got = json.loads(r.read().decode("utf-8", "replace") or "{}")
    return int((got or {}).get("known") or 0)


def stays(shell):
    """Whether the open project keeps its bug notes on the machine (Settings ▸ Project)."""
    try:
        p = shell.engine.project(header=True)
        return bool(p.get("open") and (p.get("props") or {}).get(STAY))
    except Exception:  # noqa: BLE001
        return False


def mark_sent(folder, how):
    import time
    try:
        with open(os.path.join(folder, SENT), "w", encoding="utf-8") as f:
            json.dump({"how": how, "when": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    except OSError:
        pass


def unsent():
    """The notes not sent yet, newest first: their folders."""
    root = bug_notes.folder()
    try:
        all_ = sorted((os.path.join(root, d) for d in os.listdir(root)), reverse=True)
    except OSError:
        return []
    return [d for d in all_ if os.path.isfile(os.path.join(d, "note.md")) and not os.path.exists(os.path.join(d, SENT))]


class SendBox(QtWidgets.QDialog):
    """A note as it will go, to read and change, and the ways to send it."""

    done_sending = QtCore.Signal(object, object)  # the relay's answer, or why it didn't go

    def __init__(self, shell, folder):
        super().__init__(QtWidgets.QApplication.activeWindow())
        from . import help as H
        self.shell, self.folder = shell, folder
        ctx = self.ctx = C.ShellCtx(shell)
        t = ctx.theme
        self.setWindowTitle(TX.tr("Send a bug note"))
        raw, self.picture = read(folder)
        try:
            project = shell.engine.project(header=True).get("path") or ""
        except Exception:  # noqa: BLE001
            project = ""
        self.print = fingerprint(raw)
        self.stay = stays(shell)
        pad = int(t.size("space_5"))
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(pad, pad, pad, pad)
        v.setSpacing(int(t.size("space_3")))
        head = QtWidgets.QLabel(TX.tr("This is what will be sent"))
        head.setFont(t.font("heading"))
        v.addWidget(head)
        self.said = QtWidgets.QLabel(TX.tr("Names of the project, of the clips and bins on screen, and every folder have been taken out. Read it through, and change "
                                     "anything you would rather not send: nothing goes until you press a button below."))
        self.said.setWordWrap(True)
        C.dim(self.said)
        v.addWidget(self.said)
        cleaned = clean(raw, project, names_on_screen(shell)).replace("- Picture: screenshot.png", "- Picture: one was kept; it goes only if Send the picture too is on")
        self.text = QtWidgets.QPlainTextEdit(cleaned)
        self.text.setFont(t.font("mono"))
        self.text.setMinimumHeight(int(t.size("row_h")) * 14)
        H.tag(self.text, "help.send_bug_note")
        v.addWidget(self.text, 1)
        # The picture: left out unless this is switched on, and said which it is.
        prow = QtWidgets.QHBoxLayout()
        prow.setSpacing(int(t.size("space_2")))
        self.with_picture = C.Toggle(ctx, TX.tr("Send the picture too"), checked=False, on_change=lambda _on: self.say_picture())
        self.with_picture.setEnabled(self.picture is not None)
        self.with_picture.setToolTip(TX.tr("Off: the picture of the window stays on this machine. On: it is sent with the note"))
        prow.addWidget(self.with_picture)
        self.picture_said = QtWidgets.QLabel()
        self.picture_said.setWordWrap(True)
        C.dim(self.picture_said)
        prow.addWidget(self.picture_said, 1)
        v.addLayout(prow)
        self.say_picture()
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(int(t.size("space_2")))
        row.addWidget(QtWidgets.QLabel(TX.tr("Email, for a question back or a link to follow it (not needed)")))
        self.email = QtWidgets.QLineEdit()
        self.email.setPlaceholderText(TX.tr("Left empty, nobody can ask you about it or tell you where it went"))
        row.addWidget(self.email, 1)
        v.addLayout(row)
        self.state = QtWidgets.QLabel("")
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        if self.stay:
            self.state.setText(TX.tr("This project keeps its bug notes on this machine (Settings ▸ Project): it can be saved as a file, not sent from here."))
        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(int(t.size("space_2")))
        self.cancel = C.Button(ctx, TX.tr("Cancel"), kind="secondary", on_click=self.reject, key=False)
        buttons.addWidget(self.cancel)
        buttons.addStretch(1)
        self.save = C.Button(ctx, TX.tr("Save as a file…"), kind="secondary", on_click=self.save_file, key=False)
        self.save.setToolTip(TX.tr("The note as it is shown here, as a .zip, to send some other way"))
        buttons.addWidget(self.save)
        self.issue = C.Button(ctx, TX.tr("Open a GitHub issue"), kind="secondary", on_click=self.open_issue, key=False)
        self.issue.setToolTip(TX.tr("For someone with a GitHub account: a new issue in editbrain's repository with this text in it. Anyone can read what is filed there"))
        buttons.addWidget(self.issue)
        self.send = C.Button(ctx, TX.tr("Send to editbrain"), kind="primary", on_click=self.send_it, key=False)
        self.send.setToolTip(TX.tr("Posted to editbrain.org, which files it where only the project reads it. The project may put a description of the problem on the public issue list, written without names, paths, the log or the picture. No account is needed"))
        buttons.addWidget(self.send)
        v.addLayout(buttons)
        for b in (self.issue, self.send):
            b.setEnabled(not self.stay)
        self.resize(int(t.size("space_5")) * 44, int(t.size("row_h")) * 24)
        self.done_sending.connect(self.sent)
        self.sending = None
        if self.print and not self.stay:
            self.ask_known()

    def say_picture(self):
        if self.picture is None:
            self.picture_said.setText(TX.tr("No picture was kept with this note."))
        elif self.with_picture.isChecked():
            self.picture_said.setText(TX.tr("The picture of the window will be sent. It shows what was on screen: your footage, your bins."))
        else:
            self.picture_said.setText(TX.tr("Not sent: the picture of the window stays on this machine."))

    def body(self):
        return self.text.toPlainText()

    def chosen_picture(self):
        return self.picture if self.with_picture.isChecked() else None

    def ask_known(self):
        """Whether others have sent this error: asked on a thread, said when it answers."""
        print_ = self.print

        def work():
            try:
                n = known(print_)
            except Exception:  # noqa: BLE001  (not reached: nothing is said)
                return
            if n:
                QtCore.QMetaObject.invokeMethod(self, "_say_known", QtCore.Qt.ConnectionType.QueuedConnection, QtCore.Q_ARG(int, n))
        threading.Thread(target=work, daemon=True, name="bug note known").start()

    @QtCore.Slot(int)
    def _say_known(self, n):
        self.state.setText(TX.trn("This error has been sent {n} time already. Sending yours adds to it, and what you typed may be what shows the cause.",
                                  "This error has been sent {n} times already. Sending yours adds to it, and what you typed may be what shows the cause.", n))

    def save_file(self):
        from . import choosers as CH
        name = "editbrain bug note " + os.path.basename(self.folder) + ".zip"  # not text
        path = CH.file(self.shell, TX.tr("Save the bug note"), os.path.join(os.path.expanduser("~"), name), "Zip (*.zip)", save=True, over=self)
        if not path:
            return
        with open(path, "wb") as f:
            f.write(zipped(self.body(), self.chosen_picture()))
        self.state.setText(TX.tr("Saved: {path}", path=path))
        mark_sent(self.folder, "saved as a file")  # not text

    def open_issue(self):
        QtWidgets.QApplication.clipboard().setText(self.body())
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(issue_address(self.body())))
        self.state.setText(TX.tr("A new issue is open in your browser, and the whole note is on the clipboard. The picture is not sent this way: "
                           "Save as a file… and drag the .zip onto the issue if it is wanted."))
        mark_sent(self.folder, "a GitHub issue")  # not text

    def send_it(self):
        if self.sending is not None:
            return
        text, picture, email = self.body(), self.chosen_picture(), self.email.text()
        self.send.setEnabled(False)
        self.state.setText(TX.tr("Sending…"))

        def work():
            try:
                self.done_sending.emit(post(text, picture, email), None)
            except Exception as ex:  # noqa: BLE001  (said in the box)
                self.done_sending.emit(None, str(ex))
        self.sending = threading.Thread(target=work, daemon=True, name="bug note send")
        self.sending.start()

    def sent(self, got, why):
        self.sending = None
        if why is not None:
            self.send.setEnabled(not self.stay)
            self.state.setText(TX.tr("It didn't go: {why}. Nothing was sent. Try again, or Save as a file… and send it another way.", why=why))
            return
        mark_sent(self.folder, "sent to editbrain")  # not text
        n = int((got or {}).get("known") or 0)
        self.shell.say(TX.tr("Bug note sent. Thank you.") + (" " + TX.tr("{people} have sent the same.", people=n) if n > 1 else ""))
        self.accept()


def review(shell, folder):
    """The Send box on a saved note; whether it was sent to editbrain."""
    box = SendBox(shell, folder)
    shell.send_box = box  # kept while it shows (checks find it here)
    ok = box.exec() == QtWidgets.QDialog.DialogCode.Accepted
    shell.send_box = None
    box.deleteLater()
    return ok


@action("help.send_bug_note", "Send a bug note…")
def send_bug_note(ctx, note=""):
    """Send a bug note that was saved (the newest not sent yet, or `note`, its folder):
    it is shown first as it will go, cleaned of the project's and clips' names and of
    every folder, and can be changed there. Send to editbrain posts it to editbrain.org,
    where only the project reads it, with no account needed (a description of the problem,
    with no names, paths, log or picture, may then be put on the public issue list); Open a GitHub issue files it
    yourself, in public; Save as a file… keeps it to send another way. The picture of the
    window goes only if Send the picture too is switched on. Nothing is sent without one of those buttons.
    A project can keep its notes on the machine: Settings ▸ Project."""
    sh = ctx.shell
    folder = note or next(iter(unsent()), "")
    if not folder or not os.path.isfile(os.path.join(folder, "note.md")):
        sh.say(TX.tr("No bug note is waiting to be sent: Help ▸ Note a bug… writes one"))
        return None
    return review(sh, folder)
