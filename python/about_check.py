"""Help ▸ About editbrain, and the license it states.

    .venv/bin/python python/about_check.py --dir /tmp/about

- The license files: LICENSE is the GNU GPL version 3, whole and unchanged (its text,
  word for word, as published, gnu.org's https addresses allowed); ADDITIONAL-TERMS
  states GPL-3.0-or-later and the three section 7 terms (the attribution, modified
  versions marked, the name); every crate of ours says GPL-3.0-or-later (but the three
  kept MIT OR Apache-2.0); the README says the same.
- Help ▸ About editbrain is on the Help menu, last; it opens a box saying the version,
  "Designed by Alan Edward Bell" and the copyright, the GPL notice (version 3 or any
  later), and the section 7 terms with the attribution word for word as in
  ADDITIONAL-TERMS; no native message box.
- Show the license shows the full text in the box: ADDITIONAL-TERMS and LICENSE as they
  are in the files; again hides it. GPLv3 on gnu.org points at the license there.
- Close closes it.
- Help ▸ What's changed… is on the Help menu, above Check for updates: the releases up to
  this one, each change with its name and a sentence, and a button to the newest's page.
  Started after an update, the same window shows once with what changed since the version
  that was there; a machine new to editbrain is shown nothing.
- Help ▸ Check for updates… is on the Help menu, above About. Chosen, it asks the
  website's file for the newest release (here a file this check serves) and says this is
  the newest, or which version is out with its release page to open. The request says
  nothing of this copy or the machine. A file that is not a release's, or a website that
  can't be reached, is said, and a link that leaves the project's pages is never opened.
- As editbrain starts the same is asked once, unless Settings ▸ General ▸ Check for
  updates at start is off: nothing said unless a newer one is out, each release asked
  about once and said in the status bar after that.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402

# The GPLv3 as gnu.org publishes it now (https addresses), and as published in 2007.
GPL3_MD5 = {"1ebbd3e34237af26da5dc08a4e440464", "d32239bcb673463ab874e80d47fae504"}
PERMISSIVE = {"color", "audio-dsp", "scopes",  # kept MIT OR Apache-2.0
              "test-vst3"}  # the vst3 crate's example gain, as it is licensed; for the plugin checks only, never shipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets

    from editbrain_shell import about
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()

    print("== the license files")
    lic = open(os.path.join(REPO, "LICENSE"), encoding="utf-8").read()
    md5 = hashlib.md5(lic.encode()).hexdigest()
    c.expect(md5 in GPL3_MD5 and lic.lstrip().startswith("GNU GENERAL PUBLIC LICENSE") and "Version 3, 29 June 2007" in lic and "END OF TERMS AND CONDITIONS" in lic,
             f"LICENSE: the GNU GPL version 3, whole and unchanged ({md5})")
    terms = open(os.path.join(REPO, "ADDITIONAL-TERMS"), encoding="utf-8").read()
    flat = " ".join(terms.split())
    c.expect("either version 3 of the License, or (at your option) any later version" in flat and all(f"section 7({k})" in flat for k in "bce")
             and about.ATTRIBUTION in flat and "Alan Edward Bell" in flat,
             "ADDITIONAL-TERMS: GPL-3.0-or-later and the three section 7 terms, the attribution word for word")
    meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--no-deps", "--offline"], cwd=REPO, capture_output=True, text=True).stdout or "{}")
    wrong = {p["name"]: p["license"] for p in meta.get("packages") or [] if p["license"] != ("MIT OR Apache-2.0" if p["name"] in PERMISSIVE else "GPL-3.0-or-later")}
    c.expect(meta.get("packages") and not wrong, f"every crate of ours GPL-3.0-or-later, but those kept permissive ({wrong or 'all'})")
    readme = " ".join(open(os.path.join(REPO, "README.md"), encoding="utf-8").read().split())
    c.expect("version 3 or later" in readme and "ADDITIONAL-TERMS" in readme and about.ATTRIBUTION.rstrip(".") in readme, "the README says the same")

    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    try:
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        print("== Help ▸ About editbrain")
        names = [name for _q, name in sh.menu_items]
        c.expect("help.about" in names and A.ACTIONS["help.about"].title == "About editbrain", "on the Help menu as About editbrain")
        A.run(A.Context(sh, None), {"action": "help.about"})
        settle(0.4)
        box = getattr(sh, "about_box", None)
        c.expect(box is not None and box.isVisible() and box.windowTitle() == "About editbrain" and not isinstance(box, QtWidgets.QMessageBox),
                 "it opens a box of its own (not a native message box)")
        if box is not None:
            c.expect(re.match(r"^Version \d+\.\d+\.\d+", box.version.text()) is not None, f"the version ({box.version.text()})")
            c.expect(box.designer.text() == "Designed by Alan Edward Bell\nCopyright © 2026 Alan Edward Bell", f"designed by, and the copyright ({box.designer.text()!r})")
            c.expect("GNU General Public License" in box.notice.text() and "either version 3 of the License, or (at your option) any later version" in box.notice.text()
                     and "WITHOUT ANY WARRANTY" in box.notice.text(), "the GPL notice: version 3 or any later, no warranty")
            c.expect(about.ATTRIBUTION in box.terms.text() and box.terms.text().count("\n") == 2, "the three section 7 terms, the attribution word for word")
            c.expect(not box.text.isVisible(), "the license's text folded at first")
            box.show_text.click()
            settle(0.2)
            shown = box.text.toPlainText()
            c.expect(box.text.isVisible() and lic in shown and terms in shown and box.show_text.text() == "Hide the license",
                     f"Show the license: the full text, ADDITIONAL-TERMS and LICENSE as in the files ({len(shown)} characters)")
            box.show_text.click()
            settle(0.1)
            c.expect(not box.text.isVisible(), "and again hides it")
            c.expect(about.GPL_URL == "https://www.gnu.org/licenses/gpl-3.0.html" and box.web.toolTip() == about.GPL_URL, "GPLv3 on gnu.org: the license there")
            box.accept()
            settle(0.2)
            c.expect(not box.isVisible(), "Close closes it")

        print("== Help ▸ What's changed…")
        from editbrain_shell import whats_new as WN
        two = [("0.3.0", [("Three", "c")]), ("0.2.0", [("Two", "b")]), ("0.1.9", [("One", "a")])]
        c.expect([v for v, _ in WN.since("0.1.9", "0.3.0", two)] == ["0.3.0", "0.2.0"], "after an update: every release since the one that was there, newest first")
        c.expect([v for v, _ in WN.since("0.1.10", "0.2.0", two)] == ["0.2.0"], "versions compared as numbers, and none newer than this one")
        c.expect(WN.since("0.3.0", "0.3.0", two) == [] and [v for v, _ in WN.since(None, "0.2.0", two)] == ["0.2.0"], "nothing since this one; not known what was there: this release's alone")
        versions = [v for v, _ in WN.CHANGES]
        c.expect(versions == sorted(versions, key=WN.parts, reverse=True) and all(what and text for _, ch in WN.CHANGES for what, text in ch),
                 f"the releases kept newest first, each change with a name and a sentence ({versions})")
        names = [name for _q, name in sh.menu_items]
        c.expect("help.whats_new" in names and names.index("help.whats_new") == names.index("help.check_updates") - 1
                 and A.ACTIONS["help.whats_new"].title == "What's changed…", "on the Help menu, above Check for updates")
        A.run(A.Context(sh, None), {"action": "help.whats_new"})
        settle(0.3)
        box = getattr(sh, "whats_new", None)
        c.expect(box is not None and box.isVisible() and box.items and all(WN.parts(v) <= WN.parts(about.VERSION) for v, _ in box.items),
                 f"chosen: the window, with the releases up to this one ({len(box.items) if box else 0} changes)")
        if box is not None:
            c.expect(box.url == WN.NOTES.format(box.items[0][0]) and box.url.startswith("https://github.com/editbrain-org/editbrain/releases/tag/v"), f"its button goes to the newest release's page ({box.url})")
            box.accept()
            settle(0.2)
            c.expect(getattr(sh, "whats_new", None) is None, "Close closes it")
        real_changes, WN.CHANGES = WN.CHANGES, [(about.VERSION, [("This one", "x")]), ("0.0.2", [("Before", "y")])]
        try:
            sh.engine.set_preference(WN.SEEN, remove=True)
            c.expect(WN.at_start(sh, used=False) is None and sh.engine.preferences(WN.SEEN).get(WN.SEEN) == about.VERSION,
                     "a machine starting editbrain for the first time: nothing shown, the version kept")
            c.expect(WN.at_start(sh) is None, "the same version started again: nothing shown")
            sh.engine.set_preference(WN.SEEN, "0.0.1")
            box = WN.at_start(sh)
            settle(0.3)
            c.expect(box is not None and box.isVisible() and [v for v, _ in box.items] == [about.VERSION, "0.0.2"] and sh.engine.preferences(WN.SEEN).get(WN.SEEN) == about.VERSION,
                     "started after an update: what changed since the version that was there, shown once")
            if box is not None:
                box.accept()
                settle(0.2)
            c.expect(WN.at_start(sh) is None, "and not at the next start")
            sh.engine.set_preference(WN.SEEN, remove=True)
            box = WN.at_start(sh, used=True)
            settle(0.3)
            c.expect(box is not None and [v for v, _ in box.items] == [about.VERSION], "a machine used before that never said its version (0.1.2 and earlier): this release's changes")
            if box is not None:
                box.accept()
                settle(0.2)
            sh.engine.set_preference(WN.SEEN, "99.0.0")
            c.expect(WN.at_start(sh) is None, "an older editbrain started after a newer one: nothing shown")
        finally:
            WN.CHANGES = real_changes
            sh.engine.set_preference(WN.SEEN, remove=True)

        print("== Help ▸ Check for updates…")
        import http.server
        import threading

        from editbrain_shell import updates
        mine = about.VERSION
        newest = {"version": "99.1.0", "date": "2031-02-03", "notes": "https://github.com/editbrain-org/editbrain/releases/tag/v99.1.0"}
        text, newer = updates.words(newest, mine)
        c.expect(newer and "editbrain 99.1.0 is out (2031-02-03)" in text and f"This is {mine}." in text and "Nothing is downloaded or installed" in text,
                 f"a newer release: which is out, and that nothing is downloaded ({text.splitlines()[0]})")
        c.expect(updates.words({"version": mine, "date": "", "notes": ""}, mine) == (f"This is the newest editbrain: {mine}.", False), "the same version: this is the newest")
        c.expect(updates.words({"version": "0.0.1", "date": "", "notes": ""}, mine)[1] is False, "an older one on the website is not offered")
        c.expect(updates.words({"version": "0.10.0", "date": "", "notes": ""}, "0.9.0")[1] is True, "versions compared as numbers (0.10 is after 0.9)")
        elsewhere = updates.read(json.dumps({"version": "99.1.0", "notes": "https://example.com/editbrain"}))
        c.expect(elsewhere["notes"] == "", "a link that leaves the project's pages is dropped")
        for junk in ("<html>not found</html>", "[]", json.dumps({"version": "latest"})):
            try:
                updates.read(junk)
                c.expect(False, f"what is not a release's file is refused ({junk[:20]})")
            except ValueError:
                pass
        names = [name for _q, name in sh.menu_items]
        c.expect("help.check_updates" in names and names.index("help.check_updates") == names.index("help.about") - 1
                 and A.ACTIONS["help.check_updates"].title == "Check for updates…", "on the Help menu, above About")

        served, asked = {"body": json.dumps(newest).encode()}, []

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append((self.path, dict(self.headers)))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(served["body"])

            def log_message(self, *args):
                pass

        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        opened = []
        open_page, updates.open_page = updates.open_page, opened.append
        before = os.environ.get(updates.URL_ENV)
        os.environ[updates.URL_ENV] = f"http://127.0.0.1:{site.server_port}/latest.json"

        def check_now():
            sh.told = []
            A.run(A.Context(sh, None), {"action": "help.check_updates"})
            t0 = time.perf_counter()
            while getattr(sh, "update_check", None) is not None and time.perf_counter() - t0 < 15:
                settle(0.05)
            return list(getattr(sh, "told", []))

        try:
            sh.answers = ["page"]
            told = check_now()
            c.expect(opened == [newest["notes"]] and not sh.answers and not told, f"a newer release: asked, and Open its release page opens it ({opened})")
            path, headers = asked[-1] if asked else ("", {})
            sent = " ".join([path, *headers.values()])
            c.expect(path == "/latest.json" and headers.get("User-Agent") == "editbrain" and mine not in sent and "Python" not in sent,
                     f"the request: the file, and nothing of this copy or the machine ({headers.get('User-Agent')!r})")
            served["body"] = json.dumps({"version": mine, "date": "2031-02-03", "notes": newest["notes"]}).encode()
            opened.clear()
            told = check_now()
            c.expect(told == [f"This is the newest editbrain: {mine}."] and not opened, f"the same version there: this is the newest ({told})")
            print("== at start")

            def start_now():
                sh.told = []
                started = updates.at_start(sh)
                t0 = time.perf_counter()
                while getattr(sh, "update_check", None) is not None and time.perf_counter() - t0 < 15:
                    settle(0.05)
                return started, list(getattr(sh, "told", []))

            said = []
            say, sh.say = sh.say, lambda text: (said.append(text), say(text))[1]
            sh.engine.set_preference(updates.AT_START, remove=True)
            sh.engine.set_preference(updates.TOLD, remove=True)
            n = len(asked)
            started, told = start_now()
            c.expect(started and len(asked) == n + 1 and not told and not opened and not [t for t in said if "is out" in t],
                     "on unless turned off: the website asked, and nothing said when this is the newest")
            served["body"] = json.dumps(newest).encode()
            sh.answers = ["page"]
            started, told = start_now()
            c.expect(started and opened == [newest["notes"]] and not sh.answers and sh.engine.preferences(updates.TOLD).get(updates.TOLD) == "99.1.0",
                     f"a newer release at start: asked, its page opened, and kept as asked about ({opened})")
            opened.clear()
            sh.answers = ["page"]
            started, told = start_now()
            c.expect(started and not opened and sh.answers == ["page"] and any("editbrain 99.1.0 is out" in t for t in said),
                     "the next start: nothing asked, said in the status bar")
            sh.answers = []
            sh.engine.set_preference(updates.AT_START, False)
            n = len(asked)
            started, told = start_now()
            c.expect(not started and len(asked) == n and not told, "the setting off: the website is not asked")
            sh.engine.set_preference(updates.AT_START, True)
            served["body"] = b"<html>moved</html>"
            del said[:]
            started, told = start_now()
            c.expect(started and not told and not said, "a website that can't be read at start: nothing said")
            sh.say = say
            sh.engine.set_preference(updates.AT_START, remove=True)
            sh.engine.set_preference(updates.TOLD, remove=True)
            from editbrain_shell import settings as ST
            row = next((r for r in ST.settings() if r.keys == (updates.AT_START,)), None)
            c.expect(row is not None and row.area == "General" and row.control == "toggle" and row.default is True,
                     "Settings ▸ General ▸ Check for updates at start: a toggle, on")
            served["body"] = b"<html>moved</html>"
            told = check_now()
            c.expect(len(told) == 1 and "could not be asked" in told[0], f"a file that is not a release's is said ({told})")
            site.shutdown()
            site.server_close()
            told = check_now()
            c.expect(len(told) == 1 and "could not be asked" in told[0] and not opened, f"a website that can't be reached is said ({told})")
        finally:
            updates.open_page = open_page
            sh.answers = []
            if before is None:
                os.environ.pop(updates.URL_ENV, None)
            else:
                os.environ[updates.URL_ENV] = before
    finally:
        if sh is not None:
            try:
                sh.quit()
            except Exception:  # noqa: BLE001
                pass
        if saved.get(LAYOUT) is not None:
            e.set_preference(LAYOUT, saved[LAYOUT])
    print(f"About check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
