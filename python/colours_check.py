"""The interface's colors in the Settings window.

    .venv/bin/python python/colours_check.py --dir /tmp/colours

Themes are kept in a folder of this check's own (XDG_CONFIG_HOME), never the user's.
- Settings ▸ Interface colors lists every named color with its swatch, what it
  colors and its value; Find narrows them ("pan").
- With the built-in theme in use, a change makes "My colors" (a file), chosen at once:
  the level line drawn in the new color; the built-in theme unchanged.
- The picker previews as it moves and Cancel puts back what was; its custom colors are
  kept in "shell.custom_colours".
- Usual puts one color back; Save as a new theme copies the theme in use and uses it;
  a name taken is refused; All back to the usual clears the colors of the theme in use.
"""

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import own_homes  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    own_homes(config=os.path.join(a.dir, "config"))  # themes of this check's own
    c = Check()
    e = Engine(a.socket)
    from PySide6 import QtGui, QtWidgets

    from editbrain_shell import colours as CO
    from editbrain_shell import layout as L
    from editbrain_shell import theme as T
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    e.set_preference(LAYOUT, L.default())
    was = {k: e.preferences(k).get(k) for k in (T.THEME, CO.CUSTOM_COLOURS)}
    e.set_preference(T.THEME, "dark")
    sh = Shell(e)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)
    try:
        settle(1.0)
        sh.show_settings(area="Interface colors")
        settle(0.3)
        win = sh.settings_window
        row = next(r for r in win.rows if r.s.control == "colours")
        ed = row.w
        c.expect(row.isVisible() and set(ed.lines) == set(T.COLORS) and ed.lines["level"][2].text() == T.COLORS["level"][0],
                 f"Interface colors lists every named color ({len(ed.lines)}), with its value")
        ed.filter.setText("pan")
        settle(0.1)
        shown = [n for n, ws in ed.lines.items() if ws[0].isVisibleTo(ed)]
        c.expect("pan" in shown and "level" not in shown, f"Find narrows them ({shown})")
        ed.filter.clear()

        print("== a change makes a theme of your own")
        ed.run(CO.set_colour, sh, "level", "#22aa44")
        settle(0.3)
        mine = os.path.join(T.themes_dir(), "My colors.json")
        kept = json.load(open(mine, encoding="utf-8")) if os.path.isfile(mine) else {}
        c.expect(kept.get("colors") == {"level": "#22aa44"} and e.preferences(T.THEME).get(T.THEME) == "My colors",
                 f"with the built-in theme in use, a change makes “My colors”, chosen at once ({kept})")
        c.expect(sh.theme.color("level").name() == "#22aa44" and ed.lines["level"][2].text() == "#22aa44" and ed.lines["level"][3].isEnabled(),
                 "the interface draws with it, and the line shows it with Usual")
        c.expect(T.Theme().color("level").name() == T.COLORS["level"][0], "the built-in theme is unchanged")
        ed.run(CO.set_colour, sh, "pan", "#ffffff")
        settle(0.2)
        c.expect(json.load(open(mine, encoding="utf-8"))["colors"] == {"level": "#22aa44", "pan": "#ffffff"} and e.preferences(T.THEME).get(T.THEME) == "My colors",
                 "the next change goes into the same theme")

        print("== the picker")
        tl = sh.widgets["timeline"].instance
        ed.preview("level", QtGui.QColor("#123456"))
        c.expect(sh.theme.color("level").name() == "#123456", "picking previews the color in the interface")
        ed.preview("level", QtGui.QColor("#22aa44"))
        c.expect(sh.theme.color("level").name() == "#22aa44" and json.load(open(mine, encoding="utf-8"))["colors"]["level"] == "#22aa44",
                 "and Cancel puts back what was, nothing kept")
        QtWidgets.QColorDialog.setCustomColor(0, QtGui.QColor("#abcdef"))
        ed.keep_custom()
        c.expect((e.preferences(CO.CUSTOM_COLOURS).get(CO.CUSTOM_COLOURS) or [None])[0] == "#abcdef", "the picker's custom colors are kept")
        del tl

        print("== back, save as, all back")
        ed.lines["pan"][3].click()
        settle(0.2)
        c.expect(json.load(open(mine, encoding="utf-8"))["colors"] == {"level": "#22aa44"} and sh.theme.color("pan").name() == T.COLORS["pan"][0],
                 "Usual puts one color back")
        ed.save_as("Night")
        settle(0.2)
        night = os.path.join(T.themes_dir(), "Night.json")
        c.expect(os.path.isfile(night) and json.load(open(night, encoding="utf-8"))["colors"] == {"level": "#22aa44"} and e.preferences(T.THEME).get(T.THEME) == "Night",
                 "Save as a new theme copies the theme in use and uses it")
        said = []
        real = sh.say
        sh.say = lambda t: said.append(t)
        ed.save_as("Night")
        sh.say = real
        c.expect(said and "already" in said[0], f"a name taken is refused ({said})")
        ed.usual_button.click()
        settle(0.2)
        c.expect(json.load(open(night, encoding="utf-8"))["colors"] == {} and sh.theme.color("level").name() == T.COLORS["level"][0],
                 "All back to the usual clears the theme's colors")
    finally:
        sh.quit()
        for k, v in was.items():
            e.set_preference(k, v) if v is not None else e.set_preference(k, None, remove=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Colors check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
