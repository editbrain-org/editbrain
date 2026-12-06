"""Settings exported to a file and imported again (settings.export, settings.import).

    .venv/bin/python python/settings_file_check.py --dir /tmp/settings-file

Offscreen is fine. Themes go in a folder of the check's own (XDG_CONFIG_HOME), and every
preference and engine setting changed is put back at the end.
- Every Settings row of the shell's own is in a section, and every row named as this
  machine's (MACHINE) is there; none falls into the choices remembered. Each row that
  reaches an engine setting is in the engine's table (GetSettingsTable) by its area and
  title, and each preference the engine's table has is a row's.
- Exported: the engine's part (the engine rows: sync rules, the fade at joins, not where
  renders go; the preferences it reads; own render presets) and the shell's added to it:
  its preferences, but none the shell publishes and none of this machine's (panel
  folders, its tools), and the themes folder.
- Set otherwise, then the file imported with Timeline, Sound, Colors and Keyboard ticked:
  snapping, the fade, the theme (its file written, the shell using it) and a key come
  back, live; the bins' text size, not ticked, stays as it was. A backup was saved
  first, holding the settings as they were; imported, it puts them back.
- The dialog lists the file's sections, all ticked. A file that is not one, one from a
  newer editbrain, and a section the file has not are refused.
- Edit > Export settings… and Import settings…, and the Settings window's buttons.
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
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402

THEME = "Settings check"
KEY = "ctrl+alt+shift+f12"



def top_menu(q):
    """The menu bar menu an entry is in, through its submenus ("&Bin")."""
    m = q.parent()
    while m.parent() is not None and m.parent().inherits("QMenu"):
        m = m.parent()
    return m.title()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    own_homes(config=os.path.join(d, "xdg"))
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences()
    st0 = e.status()
    sh = None
    made = []
    try:
        from PySide6 import QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import settings as S
        from editbrain_shell import settings_file as F
        from editbrain_shell import theme as T
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def run(name, **args):
            r = A.ACTIONS[name].fn(A.Context(sh, None), **args)
            settle(0.4)
            return r

        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)

        print("== what a file holds")
        rows = {(s.area, s.title) for s in S.settings()}
        stale = [r for r in F.MACHINE if r not in rows]
        c.expect(not stale, f"every row named as this machine's is a row ({stale})")
        table = e.settings_table()
        engines = {p["key"] for p in table["preferences"]}
        other = [(s.area, s.title) for s in F.rows() if F.section_of(s) == F.OTHER and not set(s.keys) <= engines]
        c.expect(not other, f"every row of the shell's own that is exported is in a section ({other})")
        theirs = {s["name"]: s for s in table["settings"]}
        reach = [f"{s.area}/{s.title}" for s in S.settings() if s.engine and s.get is not None]
        c.expect(sorted(reach) == sorted(theirs), f"every row that reaches an engine setting is in the engine's table, and the table has no other ({sorted(set(reach) ^ set(theirs))})")
        row_of = {k: s for s in S.settings() for k in s.keys}
        strays = [p["key"] for p in table["preferences"] if p["key"] not in row_of]
        apart = [p["key"] for p in table["preferences"] if p["key"] in row_of and not p["machine"] and F.section_of(row_of[p["key"]]) != p["section"]]
        c.expect(not strays and not apart and table["sections"] == [n for n, _ in F.SECTIONS] + [F.OTHER],
                 f"every preference of the engine's table is a row's, in the section the row is shown under; the sections' names and order are one list ({strays}, {apart})")
        e.set_preference("shell.panel_paths", [os.path.join(d, "panels")])
        data = F.gather(A.Context(sh, None))
        prefs = data["preferences"]
        c.expect(not set(prefs) & F.PUBLISHED and "shell.keys" in e.preferences("shell.keys"), f"no preference the shell publishes ({sorted(set(prefs) & F.PUBLISHED)})")
        c.expect("shell.panel_paths" not in prefs and "transcribe.tools" not in prefs, "none of this machine's (panel folders, its tools)")
        c.expect("renders.background" in e.export_settings()["data"]["preferences"] or e.preferences("renders.background") == {}, "the preferences the engine reads are in its own part")
        c.expect("shell.layout" in prefs, "the layout, with its toolbars")
        c.expect("Editing/Sync rules" in data["engine"] and "Sound/Fade at sound joins" in data["engine"] and "Output/Renders go to" not in data["engine"],
                 f"the engine's rows, not where renders go ({sorted(data['engine'])})")
        e.set_preference("shell.panel_paths", remove=True)

        print("== exported with no session open")
        # Playback's settings are the engine's whether or not a monitor has anything loaded:
        # exported with none, they hold what is set (they once said the status's empty value).
        e.close_session()
        shown = lambda: e.export_settings()["data"]["engine"].get("Playback/Fast shuttle shows proxies")  # noqa: E731
        was = shown()
        e.set_shuttle(proxies=False, save_as_default=True)
        off = shown()
        e.set_shuttle(proxies=True, save_as_default=True)
        on = shown()
        # What it was before is whatever the steps above left: only what is set here is held.
        c.expect(off is False and on is True,
                 f"Fast shuttle shows proxies, exported with no session open: as set ({off} off, {on} on; {was} before)")

        print("== exported, changed, imported")
        os.makedirs(T.themes_dir(), exist_ok=True)
        with open(os.path.join(T.themes_dir(), f"{THEME}.json"), "w", encoding="utf-8") as f:
            json.dump({"name": THEME, "colors": {"window": "#203040"}}, f)
        e.set_preference("shell.theme", THEME)
        e.set_preference("timeline.snap", False)
        e.set_sound_joins(fade_ms=7.0, save_as_default=True)
        e.set_preference("shell.keymap", {"changes": {"anywhere": {KEY: "shell.settings"}}})
        sizes0 = e.preferences("shell.text_size").get("shell.text_size")
        if not sizes0:  # a text size of its own, for the file's Interface size and text (a fresh machine has none)
            e.set_preference("shell.text_size", {"help": 110})
        settle(0.5)
        exported = os.path.join(d, "mine.ebsettings")
        r = run("settings.export", path=exported)
        made.append(exported)
        c.expect(r == exported and os.path.isfile(exported), f"exported to {exported}")
        on_file = F.read(exported)
        c.expect(on_file["format"] == "editbrain settings" and on_file["version"] == 1, "a settings file, version 1")
        c.expect(THEME in on_file["themes"] and on_file["preferences"].get("timeline.snap") is False, "with the theme file and snapping off")
        print(f"  ({os.path.getsize(exported) // 1024} KB)")

        os.remove(os.path.join(T.themes_dir(), f"{THEME}.json"))
        e.set_preference("shell.theme", remove=True)
        e.set_preference("timeline.snap", True)
        e.set_sound_joins(fade_ms=3.0, save_as_default=True)
        e.set_preference("shell.keymap", {"changes": {}})
        e.set_preference("shell.text_size", {"bins": 15})
        settle(0.5)
        c.expect(sh.theme.name == "dark" and KEY not in sh.keymap.get("anywhere", {}), "set otherwise: the built-in theme, the key gone")

        d0 = F.ImportDialog(sh.windows[0], exported, on_file, F.sections(e, on_file))
        names = list(d0.ticks)
        c.expect(set(names) >= {"Keyboard", "Timeline", "Sound", "Colors", "Interface size and text", "Layouts and toolbars"} and all(t.isChecked() for t in d0.ticks.values()),
                 f"the dialog lists the file's sections, all ticked ({names})")
        d0.deleteLater()

        before = set(os.listdir(F.backups_dir())) if os.path.isdir(F.backups_dir()) else set()
        r = run("settings.import", path=exported, only=["Timeline", "Sound", "Colors", "Keyboard"])
        backups = sorted(set(os.listdir(F.backups_dir())) - before)
        made.extend(os.path.join(F.backups_dir(), b) for b in backups)
        c.expect(r is not None and not r["problems"], f"imported, nothing refused ({r and r['problems']})")
        c.expect(e.preferences("timeline.snap").get("timeline.snap") is False, "snapping off again")
        c.expect(abs(e.status().join_fade_ms - 7.0) < 1e-6, f"the fade at joins 7 ms again ({e.status().join_fade_ms})")
        c.expect(os.path.isfile(os.path.join(T.themes_dir(), f"{THEME}.json")) and sh.theme.name == THEME and sh.theme.color("window").name() == "#203040",
                 f"the theme's file written and the shell using it ({sh.theme.name})")
        c.expect(sh.keymap.get("anywhere", {}).get(KEY) == "shell.settings", "the key, live")
        c.expect(e.preferences("shell.text_size").get("shell.text_size") == {"bins": 15}, "the bins' text size, not ticked, stays")
        c.expect(len(backups) == 1 and r["backup"].endswith(backups[0]), f"a backup saved first ({backups})")
        back = F.read(r["backup"]) if backups else {}
        c.expect(back.get("preferences", {}).get("timeline.snap") is True and abs(back.get("engine", {}).get("Sound/Fade at sound joins", 0) - 3.0) < 1e-6,
                 "holding the settings as they were")
        if backups:
            r2 = run("settings.import", path=r["backup"], only=list(F.sections(e, back)))
            made.append(r2["backup"])
            c.expect(e.preferences("timeline.snap").get("timeline.snap") is True and abs(e.status().join_fade_ms - 3.0) < 1e-6 and KEY not in sh.keymap.get("anywhere", {}),
                     "imported, the backup puts them back")
            c.expect(not r2["problems"], f"every section of it, nothing refused ({r2['problems']})")
            c.expect(r2["backup"] != r["backup"], "the second backup a file of its own")

        print("== refused")
        for what, content, words in (("a file that is not one", {"hello": 1}, "bad.ebsettings is not an editbrain settings file"),
                                     ("one from a newer editbrain", {"format": "editbrain settings", "version": 2}, "newer editbrain")):
            p = os.path.join(d, "bad.ebsettings")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(content, f)
            try:
                run("settings.import", path=p, only=["Sound"])
                c.expect(False, f"{what} refused")
            except Exception as ex:  # noqa: BLE001
                c.expect(words in str(ex), f"{what} refused ({ex})")
        with open(p, "w", encoding="utf-8") as f:
            f.write("not json")
        try:
            F.read(p)
            c.expect(False, "a file that is not JSON refused")
        except ValueError as ex:
            c.expect("is not a settings file" in str(ex), f"a file that is not JSON refused ({ex})")
        try:
            run("settings.import", path=exported, only=["Nothing"])
            c.expect(False, "a section the file has not refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("Nothing" in str(ex), f"a section the file has not refused ({ex})")

        print("== where they are")
        from editbrain_shell import actions as A_
        c.expect(A_.NOT_IN_BAR["settings.export"][0] == "settings" and A_.NOT_IN_BAR["settings.import"][0] == "settings",
                 "their home is the Settings window (they are not in the menu bar)")
        sh.show_settings()
        settle(0.3)
        texts = [b.text() for b in sh.settings_window.findChildren(QtWidgets.QPushButton)]
        c.expect("Export…" in texts and "Import…" in texts, "and the Settings window's buttons")
        sh.settings_window.hide()
    finally:
        if sh is not None:
            sh.quit()
        now = e.preferences()
        for k in now:
            if k not in saved:
                e.set_preference(k, remove=True)
        for k, v in saved.items():
            if now.get(k) != v:
                e.set_preference(k, v)
        e.set_sound_joins(fade_ms=st0.join_fade_ms, save_as_default=True)
        for p in made:
            if p and os.path.exists(p):
                os.remove(p)
        shutil.rmtree(d, ignore_errors=True)
    print(f"Settings file check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
