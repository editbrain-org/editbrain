"""What the shell says of a check of files (editbrain_shell/file_check.py) and the splash
(busy_notice.py): no engine needed. The check itself is the engine's (file_checks.rs, its
unit tests; engine_alone_check.py runs one).

    .venv/bin/python python/file_check_check.py --dir /tmp/file_check

- What the Media tab's line says of the last check: never checked, how many files and
  when, how many missing.
- The splash: each stage said with how far the start has got; its picture drawn.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(tempfile.gettempdir(), "file_check"))
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.environ["XDG_CACHE_HOME"] = os.path.join(a.dir, "cache")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from editbrain_shell import busy_notice as BN
    from editbrain_shell import file_check as FC
    fails = []

    def expect(ok, what):
        print(("  ok: " if ok else "  FAIL: ") + what)
        if not ok:
            fails.append(what)

    print("== what the Media tab says of a check")
    expect(FC.words(None) == "Files not checked on this machine", "a library never checked here says so")
    back = {"at": time.time(), "files": 122, "folders": 4, "missing": {"lib#5", "lib#900", "lib#901"}}
    expect(FC.words(back).startswith("122 files checked today ") and FC.words(back).endswith(": 3 missing"), f"the Media tab's line ({FC.words(back)})")
    expect(FC.words({**back, "missing": set()}).endswith(": all there"), "nothing missing: all there")
    expect(FC.when_words(time.time() - 86400).startswith("yesterday ") and "today" not in FC.when_words(time.time() - 40 * 86400), "when it was made, in words")

    print("== the splash")

    class Fake:
        hold, shown = True, False

        def __init__(self):
            self.told = []

        def send(self, msg):
            self.told.append(msg)
    was, BN.STARTING = BN.STARTING, Fake()
    try:
        BN.say("Reading projects and libraries…", step="inventory")
        BN.say("Opening MyFilm…", at=(100, 200), step="project")
        BN.say("Reading MyFilm's transcripts…")
        told = BN.STARTING.told
    finally:
        BN.STARTING = was
    expect(all(m.get("splash") for m in told) and (told[0]["step"], told[0]["steps"]) == (2, 5) and told[1]["step"] == 3 and (told[1]["x"], told[1]["y"]) == (100, 200)
           and "step" not in told[2], f"each stage said on the splash, with how far the start has got ({told})")
    shot = os.path.join(a.dir, "splash.png")
    if os.path.exists(shot):
        os.remove(shot)
    r = subprocess.run([sys.executable, "-m", "editbrain_shell.busy_notice", "--try-splash", "Opening MyFilm…", "--shot", shot],
                       env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path[:2])}, capture_output=True, text=True, timeout=60, cwd=os.path.dirname(HERE))
    from PySide6 import QtGui
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
    img = QtGui.QImage(shot)
    shades = {img.pixelColor(x, y).name() for x in range(0, img.width(), 6) for y in range(0, img.height(), 6)} if not img.isNull() else set()
    expect(r.returncode == 0 and not img.isNull() and img.width() >= 400 and len(shades) >= 8, f"its picture is drawn: the mark, the name, the stage and the bar ({img.width()}x{img.height()}, {len(shades)} shades)")
    del app
    for f in fails:
        print(f"FAIL: {f}")
    print(f"File check check: {'FAIL' if fails else 'PASS'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
