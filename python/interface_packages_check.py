"""The interface as a package, and the default interface always there (interface.py).

    .venv/bin/python python/interface_packages_check.py --dir /tmp/interfaces

In a config folder of the check's own (XDG_CONFIG_HOME), never the user's:
- One's own interface wrecked: a key moved off the Assistant, a layout of the timeline
  alone, the timeline following by scrolling, and a panel file that doesn't load.
- The default interface starts over it as installed: Avid's composer layout, the keys as
  they come, the setting as it comes, the broken panel not loaded, a notice saying so
  with Back to my interface and Make this mine; one's own left exactly as it was.
- A change made in the default interface is kept apart from one's own, and gone the next
  time it starts (fresh each time).
- One's own saved as a package: one file, its settings and its panel in it. Loading
  "editbrain default" saves what was there first (a package in backups), moves the panel
  file aside (not deleted) and takes the settings away; loading the package back puts
  them all back.
- A package from another machine bringing a panel names it; loaded without panels, none
  is written.
- Make this mine: the default interface's settings become one's own, one's own saved first.
- Window ▸ Interface has Save, Load (the default first), Start the default interface,
  Back to my interface, Make this mine and the folder.
"""

import argparse
import json
import os
import shutil
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["EDITBRAIN_CHECK"] = "1"
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import own_homes, key_label  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, shape  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    config = os.path.join(a.dir, "config")
    shutil.rmtree(config, ignore_errors=True)
    os.makedirs(os.path.join(config, "editbrain", "panels"))
    own_homes(config=config)  # the check's own, never the user's
    from PySide6 import QtWidgets
    from editbrain_shell import interface as I
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import KEYMAP, LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def own(key):
        return e.preferences(key).get(key)

    keys = I.default_keys()
    saved = {k: own(k) for k in keys}
    for k in list(e.preferences(I.PREFIX)):
        e.set_preference(k, remove=True)
    sh = None
    try:
        print("== one's own, wrecked")
        lone = {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "normal", "page": 0,
                             "pages": [{"root": L.tabs(L.panel("timeline", "timeline", "Timeline"))}]}]}
        e.set_preference(LAYOUT, lone)
        e.set_preference(KEYMAP, {"anywhere": {"ctrl+alt+a": "editbrain.play_stop"}})
        e.set_preference("timeline.follow", "scroll")
        broken = os.path.join(config, "editbrain", "panels", "broken.py")
        with open(broken, "w", encoding="utf-8") as f:
            f.write("this is not python (\n")
        wrecked = {k: own(k) for k in (LAYOUT, KEYMAP, "timeline.follow")}

        print("== the default interface, over it")
        os.environ[I.DEFAULT_ENV] = "1"
        os.environ.pop(I.DEFAULT_ENV + "_STARTED", None)
        sh = Shell(e)
        settle(1.0)
        got = sh.snapshot()

        c.expect(shape(got) == shape(L.default()), "Avid's composer layout, as installed")
        c.expect(sh.key_text("window.assistant") == key_label("Ctrl+Alt+A"), f"the keys as they come (Ctrl+Alt+A the Assistant's: {sh.key_text('window.assistant')!r})")
        c.expect(sh.engine.preferences("timeline.follow").get("timeline.follow") is None, "the setting as it comes")
        c.expect(broken not in sh.file_kinds and broken not in getattr(sh.kinds, "dirs", []), "the broken panel not loaded")
        n = getattr(sh, "default_notice", None)
        buttons = [b.text() for b in n.findChildren(QtWidgets.QPushButton)] if n is not None else []
        c.expect(n is not None and buttons == ["Back to my interface", "Make this mine"], f"a notice says so, with Back and Make this mine ({buttons})")
        c.expect({k: own(k) for k in wrecked} == wrecked, "one's own left exactly as it was")

        sh.engine.set_preference("timeline.follow", "page")
        settle(0.3)
        c.expect(own(I.PREFIX + "timeline.follow") == "page" and own("timeline.follow") == "scroll", "a change in it kept apart from one's own")
        sh.quit()
        settle(0.3)
        os.environ.pop(I.DEFAULT_ENV + "_STARTED", None)
        sh = Shell(e)
        settle(0.8)
        t0 = time.perf_counter()  # its window's state settled (under Hyprland, maximized a moment after it shows)
        while (not sh.windows[0].isMaximized() or sh.timer.isActive()) and time.perf_counter() - t0 < 3:
            settle(0.05)  # and kept (the layout is saved a moment after it changes)
        c.expect(sh.engine.preferences("timeline.follow").get("timeline.follow") is None and own(I.PREFIX + "timeline.follow") is None,
                 "started again, it is fresh: the change is gone")

        print("== Make this mine")
        sh.engine.set_preference("timeline.follow", "page")
        settle(0.2)
        I.adopt_default(sh.default_view)
        c.expect(own("timeline.follow") == "page" and shape(own(LAYOUT) or L.default()) == shape(L.default()) and own(KEYMAP) is None and not os.path.exists(broken),
                 f"the default interface's settings are one's own now (follow {own('timeline.follow')!r}, Avid's layout "
                 f"{shape(own(LAYOUT) or L.default()) == shape(L.default())}, the keys as they come {own(KEYMAP) is None}, no own panel {not os.path.exists(broken)})")
        backups = sorted(os.listdir(I.backups_dir()))
        first = next((f for f in backups if f.endswith(I.EXT)), None)
        info = I.read(os.path.join(I.backups_dir(), first)) if first else {}
        c.expect(info.get("prefs", {}).get("timeline.follow") == "scroll" and "broken.py" in info.get("files", {}).get("panels", []),
                 f"one's own saved first, its panel in it ({first})")
        sh.quit()
        settle(0.3)
        sh = None
        os.environ.pop(I.DEFAULT_ENV, None)
        os.environ.pop(I.DEFAULT_ENV + "_STARTED", None)

        print("== packages")
        I.load(e, os.path.join(I.backups_dir(), first))  # back to the wrecked one, from its backup
        c.expect({k: own(k) for k in wrecked} == wrecked and os.path.exists(broken), "a backup loads back exactly, its panel file again")
        path = I.save(e, "Mine")
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            mine = json.loads(z.read("interface.json"))
        c.expect(path.endswith("Mine.ebinterface") and "panels/broken.py" in names and mine["prefs"].get("timeline.follow") == "scroll"
                 and mine["prefs"].get(KEYMAP) == wrecked[KEYMAP], f"one's own saved as one file, settings and panel in it ({names})")
        c.expect("shell.scale" not in mine["prefs"] and all(k not in mine["prefs"] for k in I.MACHINE), "nothing of this machine's in it")
        before = len(os.listdir(I.backups_dir()))
        I.load(e, None)
        aside = [d for d in os.listdir(I.backups_dir()) if d.startswith("files ")]
        c.expect(own("timeline.follow") is None and own(LAYOUT) is None and not os.path.exists(broken) and len(os.listdir(I.backups_dir())) > before
                 and any(os.path.exists(os.path.join(I.backups_dir(), d, "panels", "broken.py")) for d in aside),
                 "loading editbrain default saves what was there and moves the panel aside, not deleted")
        I.load(e, path)
        c.expect({k: own(k) for k in wrecked} == wrecked and os.path.exists(broken), "loading the package back puts it all back")

        print("== from another machine")
        other = os.path.join(a.dir, "Theirs.ebinterface")
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(other, "w") as dst:
            for n in src.namelist():
                data = src.read(n)
                if n == "interface.json":
                    j = json.loads(data)
                    j.update(name="Theirs", machine="somewhere-else")
                    data = json.dumps(j)
                dst.writestr(n, data)
        info = I.read(other)
        c.expect(I.foreign_panels(info) == ["broken.py"], f"a package from another machine names the panel it brings ({I.foreign_panels(info)})")
        I.load(e, other, panels=False)
        c.expect(not os.path.exists(broken) and own("timeline.follow") == "scroll", "loaded without panels, none is written; its settings are")

        print("== the menu")
        sh = Shell(e)
        settle(0.8)
        win = next(q.menu() for q in sh.windows[0].menuBar().actions() if q.text() == "&Window")
        sub = next((q.menu() for q in win.actions() if q.menu() is not None and q.text() == "Interface"), None)
        items = [q.text().split("\t")[0] for q in sub.actions() if q.text()] if sub else []
        load = next((q.menu() for q in sub.actions() if q.menu() is not None), None) if sub else None
        if load is not None:
            load.aboutToShow.emit()
        listed = [q.text() for q in load.actions() if q.text()] if load else []
        c.expect(items[:1] == ["Save the interface as a package…"] and "Start the default interface" in items and "Back to my interface" in items
                 and "Make the default interface mine" in items and "Open the interfaces folder" in items, f"Window ▸ Interface ({items})")
        c.expect(listed[:1] == ["editbrain default  (as installed)"] and "Mine" in listed and listed[-1] == "From a file…", f"Load lists the default first, then the packages ({listed})")
    finally:
        if sh is not None:
            sh.quit()
            settle(0.3)
        os.environ.pop(I.DEFAULT_ENV, None)
        os.environ.pop(I.DEFAULT_ENV + "_STARTED", None)
        for k in list(e.preferences(I.PREFIX)):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v) if v is not None else e.set_preference(k, remove=True)
    print(f"Interface packages check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
