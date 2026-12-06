"""File and folder choosers open inside a window, never as windows of their own.

    .venv/bin/python python/choosers_check.py --dir /tmp/choosers

A window of its own over the monitors while they play slows how they're shown to about
15 frames a second, and the desktop's chooser then never draws. Offscreen, no engine:
- No shell code asks Qt for a chooser of its own (QFileDialog.get…, or a QFileDialog
  made anywhere but choosers.py).
- A folder, a file to save, and files chosen: each chooser a child inside the window
  asked for (a dialog's, given `over`; else the first window), what was picked returned.
- A dialog too small to choose in grows while the chooser is inside it and is covered
  by it whole, and is its own size, showing what it held, again after.
"""

import argparse
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "folder"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    c = Check()

    print("== the code")
    root = os.path.join(HERE, "editbrain_shell")
    found = []
    for dirpath, _, names in os.walk(root):
        for n in names:
            if not n.endswith(".py") or n == "choosers.py":
                continue
            p = os.path.join(dirpath, n)
            for i, line in enumerate(open(p, encoding="utf-8"), 1):
                if re.search(r"QFileDialog\s*[.(]", line):
                    found.append(f"{os.path.relpath(p, HERE)}:{i}: {line.strip()}")
    for f in found:
        print("   ", f)
    c.expect(not found, f"no chooser of Qt's own outside choosers.py ({len(found)} found)")

    print("== choosing")
    from PySide6 import QtCore, QtWidgets
    app = QtWidgets.QApplication([])
    from editbrain_shell import choosers as CH

    class Shell:
        def __init__(self):
            self.windows = [QtWidgets.QMainWindow()]
            self.windows[0].resize(1200, 800)
            self.windows[0].show()

        def clear_of_monitors(self, win, r):
            return r.topLeft()
    sh = Shell()
    dlg = QtWidgets.QDialog(sh.windows[0])
    dlg.resize(700, 500)
    dlg.setModal(True)
    dlg.show()
    seen = {}

    def answer(*paths):
        def go():
            for top in QtWidgets.QApplication.topLevelWidgets():
                for ch in top.findChildren(CH.Chooser):
                    if ch.isVisible():
                        seen["window"], seen["own"] = ch.window(), ch.isWindow()
                        seen["size"], seen["room"] = (ch.width(), ch.height()), (ch.window().width(), ch.window().height())
                        seen["at"] = (ch.x(), ch.y())
                        seen["under"] = [w for w in ch.window().findChildren(QtWidgets.QLabel) if w.isVisible() and not ch.isAncestorOf(w)]
                        if os.environ.get("EDITBRAIN_CHECK_SHOT"):  # a picture of the window, to look at
                            ch.window().grab().save(os.path.join(os.environ["EDITBRAIN_CHECK_SHOT"], f"chooser_{len(os.listdir(os.environ['EDITBRAIN_CHECK_SHOT']))}.png"))
                        ch.selectFile(" ".join(f'"{os.path.basename(p)}"' for p in paths) if len(paths) > 1 else paths[0])
                        ch.accept()
                        return
            QtCore.QTimer.singleShot(20, go)
        QtCore.QTimer.singleShot(50, go)

    folder = os.path.join(d, "folder")
    answer(folder)
    got = CH.folder(sh, "A folder", d, over=dlg)
    c.expect(got == folder and seen.get("window") is dlg and not seen.get("own"), f"a folder, chosen inside the dialog ({got})")
    to = os.path.join(d, "new.ebsettings")
    answer(to)
    got = CH.file(None, "Save", d, "editbrain settings (*.ebsettings)", save=True, over=dlg)
    c.expect(got == to and seen.get("window") is dlg, f"a file to save, inside the dialog ({got})")
    for n in ("a.mov", "b.mov"):
        open(os.path.join(d, n), "w", encoding="utf-8").close()
    answer(os.path.join(d, "a.mov"), os.path.join(d, "b.mov"))
    got = CH.files(sh, "Files", d)
    c.expect(sorted(os.path.basename(p) for p in got) == ["a.mov", "b.mov"] and seen.get("window") is sh.windows[0] and not seen.get("own"),
             f"files, chosen inside the first window ({[os.path.basename(p) for p in got]})")
    print("== a small dialog")
    small = QtWidgets.QDialog(sh.windows[0])
    lay = QtWidgets.QVBoxLayout(small)
    lay.addWidget(QtWidgets.QLabel("Choose the folder it goes to."))
    small.setModal(True)
    small.show()
    small.adjustSize()
    was = (small.width(), small.height())
    answer(folder)
    got = CH.folder(sh, "A folder", d, over=small)
    c.expect(was[0] < CH.ROOM[0] and was[1] < CH.ROOM[1] and seen["room"] == CH.ROOM and seen["size"] == CH.ROOM and seen["at"] == (0, 0) and not seen["under"],
             f"a dialog too small to choose in ({was}) grows while the chooser is inside it and is covered by it whole, nothing of its own showing (the dialog {seen['room']}, the chooser {seen['size']})")
    c.expect(got == folder and (small.width(), small.height()) == was and small.findChild(QtWidgets.QLabel).isVisible(),
             f"and is its own size again after, what it holds showing ({(small.width(), small.height())})")
    small.adjustSize()
    c.expect((small.width(), small.height()) == was, "and fits itself to what it holds as before")
    shutil.rmtree(d, ignore_errors=True)
    print(f"Choosers check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
