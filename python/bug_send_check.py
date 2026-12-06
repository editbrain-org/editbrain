"""Sending a bug note: Help ▸ Send a bug note… (python/editbrain_shell/bug_send.py).

    .venv/bin/python python/bug_send_check.py --dir /tmp/bugsend

A relay of the check's own stands in for editbrain.org's (EDITBRAIN_BUG_RELAY): nothing
leaves the machine.
- Cleaning: the project's name and folder, the home folder, other paths (cut to what kind
  of file), the names on screen, the login and the machine are taken out; editbrain's own
  files keep their place in the source.
- An error editbrain caught has a fingerprint, the same whatever numbers and names it
  holds; a note of none has none.
- The Send box shows the note cleaned, to read and change; the picture's box starts
  off; one primary (Send to editbrain), with Open a GitHub issue, Save as a file… and
  Cancel.
- Send to editbrain posts what the box shows: no picture unless switched on, the email only if
  given; the note is then marked sent and no longer waits. A relay that refuses, or is not
  there, is said, and nothing is marked.
- An error others have sent is said so in the box.
- A GitHub issue's address holds the title and the text, cut where it is too long.
- A project that keeps its notes on the machine: the box only saves a file.
"""

import argparse
import http.server
import json
import os
import socket
import sys
import threading
import time
import urllib.parse
import zipfile
import io

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402


class Relay(http.server.BaseHTTPRequestHandler):
    got, answer, known = [], {"ok": True, "known": 1}, 0

    def log_message(self, *a):
        pass

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.reply(200, {"known": Relay.known if q.get("fingerprint") else 0})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        Relay.got.append(body)
        self.reply(200 if Relay.answer.get("ok") else 500, Relay.answer)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["EDITBRAIN_BUG_RELAY"] = f"http://127.0.0.1:{server.server_address[1]}/bug-notes"
    from PySide6 import QtWidgets

    from editbrain_shell import about, bug_notes, bug_send, trail
    from editbrain_shell import actions as A
    from editbrain_shell import controls as C
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()

    print("== cleaning")
    home = os.path.expanduser("~")
    user = os.environ.get("USER") or os.environ.get("USERNAME") or ""
    raw = "\n".join([
        f"- Project: {home}/Films/MyFilm/MyFilm.ebp (version 12)",
        f"opening {home}/Films/MyFilm/MyFilm Bins/b1.ebb",
        "made 42B-1 (mc): 2 angles; then Reel 5 v12 loaded",
        "reading /mnt/store/day 3/A001_C004.mov failed, and C:\\Media\\day3\\A001.mxf too",
        f'  File "{os.path.join(about.REPO, "python", "editbrain_shell", "kinds", "bins.py")}", line 120, in reload',  # as this system's tracebacks name it
        f"on {socket.gethostname()} as {user}; the MyFilm cut",
    ])
    got = bug_send.clean(raw, f"{home}/Films/MyFilm/MyFilm.ebp", ["Reel 5 v12", "42B-1 (mc)"])
    c.expect("MyFilm" not in got and got.count("<project>") >= 3, f"the project's name and folder are taken out ({got.splitlines()[0]!r})")
    c.expect(home not in got and "/mnt/store" not in got and "A001_C004" not in got and "<path>.mov" in got and "<path>.mxf" in got and "C:\\Media" not in got,
             "the home folder and every other path, cut to what kind of file it was")
    c.expect("42B-1" not in got and "Reel 5" not in got and "<name 1>" in got and "<name 2>" in got, "the names on screen")
    c.expect(os.path.join("editbrain", "python", "editbrain_shell", "kinds", "bins.py") in got and "line 120, in reload" in got, "editbrain's own files keep their place in the source")
    c.expect((len(user) < 3 or user not in got) and (len(socket.gethostname()) < 3 or socket.gethostname() not in got), "the login and the machine's name")

    print("== an error's fingerprint")
    one = bug_send.fingerprint("12:00:01  error  ValueError: clip 42 has no track 'A3' (bins.py 120)")
    two = bug_send.fingerprint("09:15:44  error  ValueError: clip 7 has no track 'A1' (bins.py 120)  (×3)")
    other = bug_send.fingerprint("12:00:01  error  KeyError: 'editbrain.name'")
    c.expect(one and one == two and one != other and bug_send.fingerprint("nothing caught here") == "", f"the same whatever numbers and names it holds; none for a note of no error ({one}, {other})")

    print("== a GitHub issue's address")
    long = "# Bug note: the bin went blank\n\n" + "x" * 9000
    adr = bug_send.issue_address(long)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(adr).query)
    c.expect(adr.startswith(bug_send.ISSUES + "/new?") and q["title"] == ["the bin went blank"] and len(q["body"][0]) < 6000 and "on the clipboard" in q["body"][0],
             f"the title and the text, cut where an address can't hold it ({len(adr)} characters)")

    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

    def settle(secs=0.3, until=None):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(0.005)
        return until() if until is not None else True

    try:
        project = os.path.join(a.dir, "MyFilm.ebp")
        e.close_project()
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(project + ext):
                os.remove(project + ext)
        e.open_project(project)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        ctx = A.Context(sh, sh.focused_panel())
        trail.clear()
        trail.did("error", "ValueError: clip 42 has no track 'A3'")
        note = A.ACTIONS["help.note_bug"].fn(ctx, text="The bin went blank after I renamed it")
        c.expect(note and note in bug_send.unsent(), "a note saved waits to be sent")

        print("== the Send box")
        box = bug_send.SendBox(sh, note)
        text = box.body()
        buttons = [(b.text(), b.property("kind")) for b in box.findChildren(C.Button)]
        c.expect("The bin went blank after I renamed it" in text and project not in text and "<project>" in text, "the note as it will go: what was typed, the project's folder taken out")
        c.expect([t for t, _ in buttons] == ["Cancel", "Save as a file…", "Open a GitHub issue", "Send to editbrain"] and [t for t, k in buttons if k == "primary"] == ["Send to editbrain"],
                 f"Cancel, Save as a file…, Open a GitHub issue, and one primary on the right, Send to editbrain ({buttons})")
        c.expect(box.picture is not None and isinstance(box.with_picture, C.Toggle) and not box.with_picture.isChecked() and box.picture_said.text().startswith("Not sent"),
                 f"Send the picture too is a switch, off to start, and the box says the picture stays ({box.picture_said.text()!r})")
        box.with_picture.setChecked(True)
        c.expect("will be sent" in box.picture_said.text() and "your footage" in box.picture_said.text(), f"switched on, it says what the picture shows ({box.picture_said.text()!r})")
        box.with_picture.setChecked(False)
        Relay.known = 3
        box.ask_known()
        c.expect(settle(5.0, lambda: "3 times already" in box.state.text()), f"an error others have sent is said so ({box.state.text()!r})")

        print("== sent to the relay")
        box.text.setPlainText(text + "\nAnd one more line typed in the box.")
        box.send_it()
        ok = settle(10.0, lambda: bool(Relay.got) and box.sending is None)
        sent = Relay.got[-1] if Relay.got else {}
        c.expect(ok and sent.get("title") == "The bin went blank after I renamed it" and "one more line typed in the box" in sent.get("text", "") and "picture" not in sent
                 and sent.get("email") == "" and sent.get("fingerprint") == box.print and sent.get("version") == about.VERSION,
                 f"what the box showed is what goes: no picture, no email, its fingerprint ({sorted(sent)})")
        c.expect(os.path.exists(os.path.join(note, bug_send.SENT)) and note not in bug_send.unsent(), "the note is marked sent and waits no longer")
        box.deleteLater()

        note2 = A.ACTIONS["help.note_bug"].fn(ctx, text="A second one")
        box = bug_send.SendBox(sh, note2)
        box.with_picture.setChecked(True)
        box.email.setText("editor@example.com")
        Relay.answer = {"ok": False, "said": "too many notes from here: try again in a while"}
        box.send_it()
        settle(10.0, lambda: len(Relay.got) >= 2 and box.sending is None)
        c.expect("didn't go" in box.state.text() and "too many notes" in box.state.text() and note2 in bug_send.unsent() and box.send.isEnabled(),
                 f"a relay that refuses is said, and the note still waits ({box.state.text()!r})")
        Relay.answer = {"ok": True, "known": 1}
        box.send_it()
        settle(10.0, lambda: len(Relay.got) >= 3 and box.sending is None)
        sent = Relay.got[-1]
        c.expect(sent.get("picture") and sent.get("email") == "editor@example.com" and note2 not in bug_send.unsent(), "switched on, the picture goes; given, the email")
        z = zipfile.ZipFile(io.BytesIO(bug_send.zipped(box.body(), box.picture)))
        c.expect(sorted(z.namelist()) == ["note.md", "screenshot.png"] and b"A second one" in z.read("note.md"), "Save as a file…: the note and the picture, as a .zip")
        box.deleteLater()

        print("== a relay that is not there")
        note3 = A.ACTIONS["help.note_bug"].fn(ctx, text="A third")
        os.environ["EDITBRAIN_BUG_RELAY"] = "http://127.0.0.1:9/bug-notes"
        box = bug_send.SendBox(sh, note3)
        box.send_it()
        settle(30.0, lambda: box.sending is None and box.state.text() != "Sending…")
        c.expect("didn't go" in box.state.text() and "Nothing was sent" in box.state.text() and note3 in bug_send.unsent(), f"said, with nothing marked ({box.state.text()[:80]!r})")
        box.deleteLater()
        os.environ["EDITBRAIN_BUG_RELAY"] = f"http://127.0.0.1:{server.server_address[1]}/bug-notes"

        print("== a project that keeps its notes")
        e.set_property(e.project(header=True)["id"], bug_send.STAY, True)
        settle(0.3)
        box = bug_send.SendBox(sh, note3)
        c.expect(bug_send.stays(sh) and not box.send.isEnabled() and not box.issue.isEnabled() and box.save.isEnabled() and "keeps its bug notes" in box.state.text(),
                 f"the box only saves a file ({box.state.text()!r})")
        box.deleteLater()
        e.set_property(e.project(header=True)["id"], bug_send.STAY, remove=True)
        c.expect("help.send_bug_note" in A.ACTIONS and callable(getattr(bug_notes.NoteBox, "save_and_send", None)), "Send a bug note… is a command, and the Note box has Save and send…")
    finally:
        if sh is not None:
            sh.quit()
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        else:
            e.set_preference(LAYOUT, remove=True)
        e.close_project()
        server.shutdown()
    print(f"Bug send check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
