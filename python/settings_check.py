"""The Settings window: every setting in one place (Ctrl+,).

    .venv/bin/python python/settings_check.py --dir /tmp/settings

- Every preference the shell reads or writes, and every field of the engine's settings
  (crates/engine/src/settings.rs), is reached by a row of the window, or listed as not
  a setting with why (settings.NOT_SETTINGS); none of those lists is stale.
- Ctrl+, opens it, and Edit > Settings…; its areas are the board's; every row shows its
  value. Opened again it comes in under 300 ms.
- Its controls change things at once: Snapping off, the snap distance to 12 px (the
  timeline uses it), the fade at sound joins to 5 ms (the engine has it), a media
  location added and removed, the record monitor's guides framed for 2.39, the medium
  zoom kept and reset. Changes made elsewhere show: a script turning snapping back on,
  the engine's fade set to 3 ms.
- The long-GOP helper's row: what it covers under its name; its line says the helper is
  ready, runs once turned on, and is let go of turned off; missing, it says where it was
  looked for and the switch is greyed. Find "phone" finds it.
- Find: "proxy" shows Playback's proxy rows alone; nonsense shows that nothing matches.
"""

import argparse
import ast
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402

SHELL = os.path.join(HERE, "editbrain_shell")
AI = os.path.join(ROOT, "python", "editbrain_ai")
GEN = os.path.join(HERE, "editbrain_gen")


def preference_keys():
    """Every preference key the shell's code reads or writes: string constants, and
    module constants named in .preferences(...) and .set_preference(...) calls."""
    trees, consts, own = [], {}, {}  # every file's constants by name; each file's own
    for d, _, files in (w for top in (SHELL, AI, GEN) for w in os.walk(top)):  # the AI connector's and making media's too
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(d, f)
                t = ast.parse(open(path, encoding="utf-8").read(), path)
                trees.append((path, t))
                for node in t.body:
                    if isinstance(node, ast.Assign):
                        # a, b = "x", "y" is two names; a = ("x", "y") is one name that is no key
                        pairs = [(tg, node.value) for tg in node.targets if not isinstance(tg, ast.Tuple)]
                        for tg in node.targets:
                            if isinstance(tg, ast.Tuple) and isinstance(node.value, ast.Tuple):
                                pairs += zip(tg.elts, node.value.elts)
                        for tg, v in pairs:
                            if isinstance(tg, ast.Name) and isinstance(v, ast.Constant) and isinstance(v.value, str):
                                consts.setdefault(tg.id, set()).add(v.value)
                                own.setdefault(path, {}).setdefault(tg.id, set()).add(v.value)
    keys = {}
    for path, t in trees:
        # x = ....preferences("timeline."), then x.get(NAME): NAME is a preference too.
        held = {}
        for node in ast.walk(t):
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and node.value.func.attr == "preferences"
                    and node.value.args and isinstance(node.value.args[0], ast.Constant) and str(node.value.args[0].value).endswith(".")):
                held[node.targets[0].id] = node.value.args[0].value
        for node in ast.walk(t):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in held and isinstance(node.args[0], ast.Name)):
                for k in own.get(path, {}).get(node.args[0].id) or consts.get(node.args[0].id, set()):
                    if k.startswith(held[node.func.value.id]):
                        keys.setdefault(k, os.path.relpath(path, ROOT))
        for node in ast.walk(t):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("preferences", "set_preference") and node.args:
                a = node.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    found = {a.value}
                elif isinstance(a, ast.Name):  # the file's own constant by that name, else any file's
                    found = own.get(path, {}).get(a.id) or consts.get(a.id, set())
                elif isinstance(a, ast.Attribute):
                    found = consts.get(a.attr, set())
                else:
                    found = set()
                for k in found:
                    if not k.endswith("."):  # a prefix: every key under it
                        keys.setdefault(k, os.path.relpath(path, ROOT))
    return keys


def engine_fields():
    src = open(os.path.join(ROOT, "crates/engine/src/settings.rs"), encoding="utf-8").read()
    body = src[src.index("pub struct Settings {"):]
    body = body[:body.index("\n}")]
    return set(re.findall(r"^\s+pub (\w+):", body, re.M))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()

    print("== every setting has a row")
    from editbrain_shell import settings as ST
    keys = preference_keys()
    for k, f in ST.ENGINE_PREFERENCES.items():  # read by the engine: there if its file names it
        if f'"{k}"' in open(os.path.join(ROOT, f), encoding="utf-8").read():
            keys.setdefault(k, f)
    reached, engine = ST.covered()
    missing = {k: f for k, f in keys.items() if k not in reached and k not in ST.NOT_SETTINGS}
    c.expect(not missing, f"every preference the shell uses is in the Settings window or not a setting ({missing or len(keys)})")
    stale = [k for k in ST.NOT_SETTINGS if k not in keys] + [k for k in reached if k not in keys]
    c.expect(not stale, f"and nothing listed is gone from the code ({stale})")
    fields = engine_fields()
    missing = fields - engine - set(ST.NOT_ENGINE_SETTINGS)
    stale = (engine | set(ST.NOT_ENGINE_SETTINGS)) - fields
    c.expect(len(fields) > 10 and not missing and not stale, f"every engine setting too ({sorted(missing) or len(fields)}; stale {sorted(stale)})")

    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.", "timeline.", "bin.")
    st0 = e.status()
    sh = None
    try:
        from PySide6 import QtCore, QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)

        print("== opening it")
        c.expect(sh.keymap.get("anywhere", {}).get("ctrl+,") == "shell.settings", "Ctrl+, opens it")
        c.expect(any(n == "shell.settings" and q.parent().title() == "&Edit" for q, n in sh.menu_items), "and Edit > Settings…")
        t0 = time.perf_counter()
        A.run(A.Context(sh, None), {"action": "shell.settings", "args": {}})
        first = (time.perf_counter() - t0) * 1e3
        settle(0.5)
        w = sh.settings_window
        c.expect(first < 800, f"first opened in {first:.0f} ms (within 800: an area's rows are made as it is shown)")
        c.expect(w is not None and w.isVisible() and [w.areas.item(i).text() for i in range(w.areas.count())] == ST.AREAS,
                 "the window, with the board's areas")
        errors = [r.error for r in w.rows if r.error]
        c.expect(not errors, f"every row shows its value ({errors or len(w.rows)} rows)")
        w.hide()
        t0 = time.perf_counter()
        sh.show_settings()
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(ms < 300, f"opened again in {ms:.0f} ms")

        def row(title):
            return next(r for r in w.rows if r.s.title == title)

        print("== changing things")
        w.open(area="Timeline")
        row("Snapping").w.setChecked(False)
        settle()
        c.expect(e.preferences("timeline.snap").get("timeline.snap") is False, "Snapping off: the preference is off")
        e.set_preference("timeline.snap", True)
        settle()
        c.expect(row("Snapping").w.isChecked(), "a script turns it on again: the window shows it")
        row("Snap distance").w.setValue(12)
        settle()
        tl = sh.widgets["timeline"].instance
        c.expect(e.preferences("timeline.snap_px").get("timeline.snap_px") == 12 and tl.snap_px == 12, f"snap distance 12 px, the timeline uses it ({tl.snap_px})")
        fade = row("Fade at sound joins").w
        fade.setValue(5)
        settle()
        c.expect(abs(e.status().join_fade_ms - 5) < 1e-6, f"the fade at sound joins to 5 ms: the engine has it ({e.status().join_fade_ms})")
        e.set_sound_joins(fade_ms=3, save_as_default=True)
        settle(0.6)
        c.expect(abs(fade.value() - 3) < 1e-6, f"set to 3 ms elsewhere, the window shows 3 ({fade.value()})")
        loc = row("Media locations")
        where = os.path.join(a.dir, "elsewhere")
        os.makedirs(where, exist_ok=True)
        loc.add("settings-check", where)
        settle()
        c.expect(dict(e.status().media_locations).get("settings-check") == where, "a media location added")
        loc.remove("settings-check", where)
        settle()
        c.expect("settings-check" not in dict(e.status().media_locations), "and removed")
        g = row("Record monitor guides")
        cb = g.parts["aspect"]
        cb.setCurrentIndex(cb.findData("2.39"))
        cb.activated.emit(cb.currentIndex())
        settle()
        import json
        m = next(m for m in e.status().monitors if m.monitor == 1)
        c.expect((json.loads(m.guides_json or "{}")).get("aspect") == "2.39", "the record monitor's guides framed for 2.39")
        e.set_monitor_guides("record", safe="", centre=False, aspect="", mask="")
        zoom = row("Medium and close zoom")
        before = e.preferences("timeline.zoom_presets").get("timeline.zoom_presets")
        zoom.press("timeline.keep_medium")
        settle()
        kept = e.preferences("timeline.zoom_presets").get("timeline.zoom_presets")
        c.expect(kept and "medium" in kept, f"Medium from now keeps the zoom ({kept})")
        zoom.press(zoom.s.buttons[-1][1])
        settle()
        c.expect(e.preferences("timeline.zoom_presets").get("timeline.zoom_presets") is None and zoom.summary.text() == "medium 30 s, close 2 s",
                 f"Reset forgets it ({zoom.summary.text()})")
        if before is not None:
            e.set_preference("timeline.zoom_presets", before)

        print("== the long-GOP helper's row")
        was_lg = e.preferences(ST.LONG_GOP).get(ST.LONG_GOP)
        try:
            e.set_preference(ST.LONG_GOP, False)
            w.open(area="Media and ingest")
            settle()
            lg = row("Cut long-GOP files while they are copied")
            texts = [x.text() for x in lg.findChildren(QtWidgets.QLabel)]
            c.expect("Phones, action cameras, mirrorless cameras" in texts and lg.state_line.text().startswith("Ready:") and lg.w.isEnabled(),
                     f"under its name what it covers; off, its line says the helper is ready ({lg.state_line.text()})")
            lg.w.setChecked(True)
            settle()
            c.expect(e.preferences(ST.LONG_GOP).get(ST.LONG_GOP) is True and lg.state_line.text().startswith("Running: editbrain-lghelper"),
                     f"turned on: the preference is on, and its line says the helper runs ({lg.state_line.text()})")
            lg.w.setChecked(False)
            settle()
            c.expect(e.long_gop_helper()["running"] is False and lg.state_line.text().startswith("Ready:"), "turned off: the helper let go of")

            class Missing:
                class engine:
                    @staticmethod
                    def long_gop_helper():
                        return {"on": False, "available": False, "running": False, "why": "/opt/editbrain/editbrain-lghelper is not there"}
            c.expect(ST._long_gop_summary(Missing) == "Not installed: /opt/editbrain/editbrain-lghelper is not there." and lg.s.enabled(Missing) is False,
                     "the helper missing: its line says where it was looked for, and the switch is greyed")
            w.find.setText("phone")
            settle(0.2)
            c.expect(lg.isVisibleTo(w), "Find: 'phone' finds it")
            w.find.clear()
        finally:
            if was_lg is None:
                e.set_preference(ST.LONG_GOP, remove=True)
            else:
                e.set_preference(ST.LONG_GOP, was_lg)

        print("== find")
        w.find.setText("proxy")
        settle(0.2)
        shown = [r.s.title for r in w.rows if r.isVisibleTo(w)]
        found = [r for r in w.rows if r.isVisibleTo(w)]
        c.expect(found and all("prox" in r.s.text() for r in found) and "Proxies" in shown and "Proxies by media location" in shown,
                 f"'proxy' finds the proxy rows, Playback's and the media locations' ({shown})")
        w.find.setText("qqzzx")
        settle(0.2)
        c.expect(w.empty.isVisibleTo(w) and not any(r.isVisibleTo(w) for r in w.rows), "nonsense: nothing matches, and it says so")
        w.find.clear()
        w.hide()
    finally:
        if sh is not None:
            sh.quit()
        prefs_back.put_back()
        e.set_sound_joins(fade_ms=st0.join_fade_ms, save_as_default=True)
    print(f"Settings check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
