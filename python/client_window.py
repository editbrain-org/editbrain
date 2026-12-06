"""A window a client owns, for the engine to present into: opens a Qt window holding an
editbrain.qt.Monitor, prints {"window": id} on a line once it is shown, and stays open
until stdin closes (or it is told "close" on stdin, or "resize W H").

    .venv/bin/python python/client_window.py --title record --size 1280x720
"""

import argparse
import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from PySide6 import QtCore, QtWidgets  # noqa: E402
from editbrain.qt import Monitor  # noqa: E402


class Bridge(QtCore.QObject):
    line = QtCore.Signal(str)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="editbrain client window")
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--at", default="", help="X,Y to place it")
    a = ap.parse_args()
    app = QtWidgets.QApplication(sys.argv[:1])
    w = QtWidgets.QWidget()
    w.setWindowTitle(a.title)
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    m = Monitor()
    lay.addWidget(m)
    width, height = (int(x) for x in a.size.split("x"))
    w.resize(width, height)
    if a.at:
        w.move(*(int(x) for x in a.at.split(",")))
    w.show()
    app.processEvents()

    def command(line):
        parts = line.split()
        if not parts or parts[0] == "close":
            app.quit()
        elif parts[0] == "resize":
            w.resize(int(parts[1]), int(parts[2]))

    b = Bridge()
    b.line.connect(command)

    def read():
        for line in sys.stdin:
            b.line.emit(line)
        b.line.emit("close")

    threading.Thread(target=read, daemon=True).start()
    print(json.dumps({"window": m.window_id()}), flush=True)
    app.exec()


if __name__ == "__main__":
    main()
