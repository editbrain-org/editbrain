"""Help: every command and panel has its help text, and F1 shows the help of what you
are at.

    .venv/bin/python python/help_check.py --dir /tmp/help

Every action (the shell's and each panel kind's) has a doc; every built-in panel kind has
its page in docs/help/panels; every help: link goes to a page. In the shell: the first
F1 opens Help on Getting started; then F1 shows the focused panel's page, or the
command of the tagged button under the pointer; F1 in an open menu and in the palette
shows the chosen command's; a key changed in the keymap shows on its panel's page at
once; search finds the pages holding every word, Enter opening the first; links, Back
and Forward go through pages; Escape goes back to the tab and panel you were at, from
the search box or the page itself. F1 from the timeline with Help built shows the page
quickly. help.show from a script takes a page id and refuses an unknown one.
"""

import argparse
import glob
import os
import shutil
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check  # noqa: E402

PREF = "shell.help"


def built_in_kinds(registry, sh, built_in):
    return {k for k in registry.panels if os.path.abspath(sh.kind_files.get(k, "")) in built_in}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain import registry
    from editbrain_shell import actions as A
    from editbrain_shell import help as H
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.")
    os.makedirs(a.dir, exist_ok=True)
    path = os.path.join(a.dir, "help check.ebp")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    shells = []
    K = QtCore.Qt.Key
    try:
        e.close_project()
        e.open_project(path)
        seq = e.add_sequence("cut", (24000, 1001), size=(1920, 1080))
        e.add_track(seq, "video", "V1")
        e.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": []})
        e.set_preference(PREF, remove=True)
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        shells.append(sh)
        keymap_was = dict(sh.changes)
        cursor_was = QtGui.QCursor.pos()

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(cond, secs=2):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if cond():
                    return True
                time.sleep(0.005)
            return False

        settle(1.0)
        print("== help text")
        undocumented = sorted(n for n, x in A.ACTIONS.items() if not x.doc)
        c.expect(not undocumented and len(A.ACTIONS) > 150, f"every one of the {len(A.ACTIONS)} commands has its help text (none without: {undocumented[:8]})")
        built_in = {os.path.abspath(f) for f in glob.glob(os.path.join(HERE, "editbrain_shell", "kinds", "*.py"))}
        kinds = sorted(k for k, v in registry.panels.items() if os.path.abspath(sh.kind_files.get(k, "")) in built_in)
        missing = [k for k in kinds if not os.path.exists(os.path.join(H.HELP, "panels", k + ".md"))]
        c.expect(len(kinds) >= 8 and not missing, f"every built-in panel kind has its page ({', '.join(kinds)}; without: {missing})")
        pages = H.pages(sh)
        bad = [(pid, link) for pid, p in pages.items() for link in re.findall(r"\(help:([^)\s]+)\)", p.text()) if link not in pages]
        empty = [pid for pid, p in pages.items() if len(p.text().strip()) < 40]
        c.expect(not bad and not empty, f"every link goes to a page and every page has text ({len(pages)} pages; bad links {bad[:4]}, empty {empty[:4]})")
        print("== every command has a home")
        bar_menus = [q.menu() for q in sh.windows[0].menuBar().actions() if q.menu() is not None]
        for m in bar_menus:  # (the Timeline menu is filled as it opens)
            m.aboutToShow.emit()

        def entries(menu, path=()):
            """(path of submenu titles, QAction) for every command under `menu`."""
            for q in menu.actions():
                if q.menu() is not None:
                    yield from entries(q.menu(), path + (q.menu().title().replace("&", ""),))
                elif not q.isSeparator() and isinstance(q.data(), str) and q.data() in A.ACTIONS:
                    yield path, q

        in_bar = {}  # command -> [(its menu's path, its QAction)]
        for m in bar_menus:
            for path, q in entries(m, (m.title().replace("&", ""),)):
                in_bar.setdefault(q.data(), []).append((path, q))
        own = {}  # a panel kind's command -> its kind: in its tab's right-click, under its commands
        for kind in registry.panels:
            tab = QtWidgets.QMenu()
            sh.panel_commands(tab, kind)
            for _path, q in entries(tab):
                if any(pa.name == q.data() for pa in registry.panels[kind].actions):
                    own[q.data()] = kind
        homeless = sorted(n for n in A.ACTIONS if n not in in_bar and n not in own and n not in A.NOT_IN_BAR)
        c.expect(not homeless and len(in_bar) > 250,
                 f"every command is in the bar, in its panel's commands or listed with its home ({len(in_bar)} in the bar, {len(own)} panels' own, {len(A.NOT_IN_BAR)} listed; with none: {homeless[:12]})")
        stale = sorted(n for n in A.NOT_IN_BAR if n not in A.ACTIONS or n in in_bar)
        c.expect(not stale, f"and the list names only commands that are, and are not in the bar ({stale})")

        # Each listed home, looked up.
        root = os.path.join(HERE, "editbrain_shell")
        sources = {}
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".py"):
                    path = os.path.join(dp, f)
                    sources[os.path.relpath(path, root).replace(os.sep, "/")] = open(path, encoding="utf-8").read()

        def named_in(name, text):
            """Whether source `text` runs command `name`: its name written there (other
            than where it is made a command), or made there from its family's stem
            (f"mask.view_{k}")."""
            if re.search(r'(?<!action\()"' + re.escape(name) + '"', text):
                return True
            last = name.rsplit(".", 1)[-1]
            stems = [name[:len(name) - len(last)] + last[:i + 1] + "{" for i, ch in enumerate(last) if ch == "_"]
            return any(s in text for s in stems)

        from editbrain_shell import menus as M
        from editbrain_shell import settings as ST
        import inspect
        default_keys = A.defaults()
        rows = ST.settings()

        def home_fault(name):
            kind, where, words = A.NOT_IN_BAR[name]
            if not words.strip():
                return "no words"
            if kind == "menu":
                if where not in M.PLACES:
                    return f"{where!r} is no place in menus.PLACES"
                # (not the lists of commands themselves, which name every one)
                built = [text for f, text in sources.items() if f not in ("actions.py", "icons.py") and f'"{where}"' in text]
                return None if any(named_in(name, text) for text in built) else f"no file that builds {where!r} offers it"
            if kind == "control":
                return None if where in sources and named_in(name, sources[where]) else f"{where} does not run it"
            if kind == "settings":
                if not where:
                    return None if named_in(name, sources["settings.py"]) else "the Settings window does not run it"
                return None if any(where in s.keys or where in (s.title, s.area) for s in rows) else f"no row of Settings is {where!r}"
            if kind == "keys":
                return None if A.keys_for(default_keys, name) else "no default key"
            if kind == "args":
                return None if len(inspect.signature(A.ACTIONS[name].fn).parameters) > 1 else "it takes no argument"
            if kind == "scripts":
                return None
            return f"{kind!r} is no kind of home"

        faults = {n: f for n in A.NOT_IN_BAR if n in A.ACTIONS for f in [home_fault(n)] if f}
        c.expect(not faults, f"each listed home is there: the place's menu offers it, the file runs it, Settings has its row, the keymap its key ({len(A.NOT_IN_BAR)} looked up; not found: {dict(list(faults.items())[:8])})")
        A.NOT_IN_BAR["trim.shows_next"], kept = ("menu", "timeline.ruler", "not there"), A.NOT_IN_BAR["trim.shows_next"]
        caught = home_fault("trim.shows_next")
        A.NOT_IN_BAR["trim.shows_next"] = kept
        c.expect(caught and home_fault("trim.shows_next") is None, f"(a home that is not there is caught: {caught})")
        c.expect("**Where:**" in H.action_text(sh, "shell.scale_150") and "Interface size" in H.action_text(sh, "shell.scale_150"),
                 "a command not in the bar says where it lives on its help page")

        print("== the bar's shape")
        win_menu = next(m for m in bar_menus if m.title() == "&Window")
        panel_lists = [q.menu() for q in win_menu.actions() if q.menu() is not None and q.text() in ("Tools", "Other panels")]
        shows_panel = {q.data() for m in panel_lists for q in m.actions() if isinstance(q.data(), str)} | {"window.bins", "window.source", "window.record", "window.timeline"}
        # (a command given a choice may be there once plain too: Sort's Tidy in the present order)
        twice = sorted(n for n, places in in_bar.items() if len(places) > 1 and n not in shows_panel and sum(1 for _p, q in places if not q.property("editbrain_args")) > 1)
        c.expect(not twice, f"each command is in the bar once (but a panel, which Window lists too, and one given a choice each time): {twice[:8]}")
        FILLED = ("Saved layouts", "Saved keymaps", "Load an interface package", "Plugin panels")  # lists of the user's own, a level further down
        long_top = {m.title().replace("&", ""): n for m in bar_menus for n in [sum(1 for q in m.actions() if not q.isSeparator())] if n > 16}
        long_sub, deep = {}, []

        def shape(menu, path):
            for q in menu.actions():
                sub = q.menu()
                if sub is None:
                    continue
                here = path + (sub.title().replace("&", ""),)
                n = sum(1 for x in sub.actions() if not x.isSeparator())
                if n > 12 and sub not in panel_lists:
                    long_sub[" ▸ ".join(here)] = n
                if len(here) > 2 and sub.title() not in FILLED:
                    deep.append(" ▸ ".join(here))
                shape(sub, here)

        for m in bar_menus:
            shape(m, (m.title().replace("&", ""),))
        c.expect(len(bar_menus) == 12 and not long_top and not long_sub and not deep,
                 f"twelve menus, none over 16 entries at its top or 12 in a submenu, none deeper than a submenu ({[m.title().replace('&', '') for m in bar_menus]}; long: {long_top} {long_sub}; deep: {deep})")
        wordy = sorted({q.text().split("\t")[0] for places in in_bar.values() for _p, q in places if len(q.text().split("\t")[0]) > 45})
        c.expect(not wordy, f"every entry's name is short (45 letters at most; longer: {wordy[:4]})")
        typed = re.compile(r"[←→↑↓]|\((?:[A-Z]|F\d+|(?:Ctrl|Alt|Shift)\+\S+)\)$")
        keyed_titles = sorted(n for n, x in A.ACTIONS.items() if typed.search(x.title)) + sorted(q.text() for places in in_bar.values() for _p, q in places if typed.search(q.text().split("\t")[0]))
        c.expect(not keyed_titles, f"no key is typed into a command's title or a menu's entry ({keyed_titles[:6]})")
        tl = next(m for m in bar_menus if m.title() == "&Timeline")
        tl_subs = [q.menu().title() for q in tl.actions() if q.menu() is not None]
        ticked = {q.data(): q.isChecked() for _p, q in entries(tl) if q.isCheckable()}
        c.expect(tl_subs == ["Tracks", "Super tracks", "Select", "Trim", "Keyframes", "Zoom", "Show"] and "timeline.snapping" in ticked and "trim.shows_both" in ticked,
                 f"the Timeline menu is the timeline's own grouping, its switches ticked as they are ({tl_subs}; ticks {sorted(ticked)[:6]})")
        tab = QtWidgets.QMenu()
        tab_names = set(sh.panel_commands(tab, "timeline"))
        c.expect({"timeline.tool_blade", "timeline.recall_tracks_3", "timeline.keep_trim_9"} <= tab_names and "timeline.tool_blade" not in in_bar,
                 "and its tab's Timeline commands has every one, the tools and numbered selections too")
        keyed = [(q, n) for q, n in sh.menu_items if sh.key_text(n)]
        unshown = [n for q, n in keyed if not q.text().endswith("\t" + sh.key_text(n))]
        c.expect(keyed and not unshown, f"each with its key beside it as the keymap has it ({len(keyed)} with keys; without: {unshown[:6]})")
        win = win_menu
        titles = {q.text().split("\t")[0] for m in [win] + win.findChildren(QtWidgets.QMenu) for q in m.actions()}
        kinds_listed = {"find", "projects", "bins", "monitor", "timeline", "title", "colour", "inspector", "scopes", "markers", "history", "transcript", "editlist", "mixer", "output", "keyboard", "help", "assistant",
                        "buttons", "buttonbar", "toolband", "compare", "settings", "generate", "interchange", "pages", "titler", "sync", "dialogue", "performances", "people", "tracking", "particles", "eq", "noise_reduction", "insert", "captions", "keyer", "project_media"}  # buttonbar, toolband: Window ▸ Toolbars; compare: a bin's Compare…
        unlisted = sorted(k for k in registry.panels if k in built_in_kinds(registry, sh, built_in) and k not in kinds_listed and k not in ("bin", "found"))  # found: a search's results, open only while they last
        c.expect({"Source", "Record", "Output", "Inspector", "Scopes", "Assistant", "Find"} <= titles and "Quit" not in titles and not unlisted,
                 f"the Window menu lists every panel, in Tools and Other panels ({sorted(titles)[:14]}; kinds not listed: {unlisted})")
        from editbrain_shell import tool_strip as TS
        tools_menu = next(m for m in panel_lists if m.title() == "Tools")
        c.expect([q.data() for q in tools_menu.actions()] == [a_ for _k, a_, _t in TS.TOOLS],
                 "Tools is the tool strip's list, in the strip's order")
        keys_doc = open(H.KEYS_FILE, encoding="utf-8").read()
        c.expect("| F1 |" in keys_doc and "Shift+F1" in keys_doc, "F1 and Shift+F1 are in docs/keys-and-mouse.md")

        win = sh.windows[0]
        win.activateWindow()  # as a click finds it: activating stalls the display for everyone
        until(win.isActiveWindow)
        settle(0.5)
        tl = sh.widgets["timeline"].instance
        canvas = tl.canvas

        def help_panel():
            h = sh.widgets.get(H.PANEL)
            return h.instance if h is not None else None

        def press(key, mods=QtCore.Qt.KeyboardModifier.NoModifier, to=None):
            QTest.keyClick(to or app.focusWidget() or win, key, mods)
            app.processEvents()

        def from_timeline():
            sh.go_to_kind("timeline")
            settle(0.1)
            QtGui.QCursor.setPos(canvas.mapToGlobal(QtCore.QPoint(canvas.width() // 2, canvas.height() // 2)))
            settle(0.1)

        print("== F1")
        from_timeline()
        press(K.Key_F1)
        settle(0.3)
        h = help_panel()
        c.expect(h is not None and h.page == "start" and sh.group_of(H.PANEL).currentWidget() is sh.widgets[H.PANEL],
                 f"the first F1 opens Help, a tab, on Getting started ({h and h.page})")
        c.expect((e.preferences(PREF).get(PREF) or {}).get("seen") is True, "and it is kept that Help has been seen")
        st = next(iter(sh.stacks()), None)
        c.expect(st is not None and st.currentIndex() == 1 and st.widget(1).isAncestorOf(sh.widgets[H.PANEL]), "over the bins, with the tools")
        press(K.Key_Escape)
        settle(0.2)
        c.expect(sh.group_of("bins").currentWidget() is sh.widgets["bins"] and sh.focused_panel()["kind"] == "timeline",
                 f"Escape: Bins in front again, the timeline with the keys ({sh.focused})")

        from_timeline()
        t0 = time.perf_counter()
        press(K.Key_F1)
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(h.page == "panel/timeline", f"then F1 from the timeline shows its page ({h.page})")
        # About 15 ms to switch and set the page, as much again to paint it: 30 to 33.
        c.expect(ms < 60, f"in {ms:.0f} ms, painted (under 60)")
        text = h.view.toPlainText()
        c.expect("Your keys here" in text and "Zoom in" in text and "Commands" in text, "the page ends with its keys and commands")
        size = lambda: (e.preferences("shell.text_size").get("shell.text_size") or {}).get("help", 100)  # noqa: E731
        was = size()
        sh.focus(H.PANEL)  # its keys are its own: with the keys in Help, its search box focused
        settle(0.1)
        press(K.Key_Equal, QtCore.Qt.KeyboardModifier.ControlModifier)
        settle(0.2)
        larger = size()
        press(K.Key_Minus, QtCore.Qt.KeyboardModifier.ControlModifier)
        settle(0.2)
        back = size()
        press(K.Key_Plus, QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.ShiftModifier)
        settle(0.2)
        plus = size()
        press(K.Key_0, QtCore.Qt.KeyboardModifier.ControlModifier)
        settle(0.2)
        c.expect(larger > was and back == was and plus > was and size() == 100,
                 f"Ctrl and + sizes Help's text up, Ctrl and - down, Ctrl+0 back to the usual ({was} → {larger} → {back} → {plus} → {size()})")
        if was != 100:
            e.set_preference("shell.text_size", {**(e.preferences("shell.text_size").get("shell.text_size") or {}), "help": was})
        press(K.Key_Escape)
        settle(0.2)

        sh.go_to_kind("timeline")
        settle(0.2)
        fit = tl.hdr.zoom.buttons["fit"] if getattr(tl, "hdr", None) is not None else tl.buttons["fit"]  # in its header now
        # F1 asks for the page of the widget under the pointer: pressed once the Fit button
        # is what is there (it may not be laid out yet, or something may be over it), else
        # the page asked for was another's and the check said only that.
        under = None
        t0 = time.time()
        while time.time() - t0 < 5:
            at = fit.mapToGlobal(fit.rect().center())
            QtGui.QCursor.setPos(at)
            settle(0.1)
            under = QtWidgets.QApplication.widgetAt(at)
            if under is fit or (under is not None and fit.isAncestorOf(under)):
                break
        else:
            named = f"{type(under).__name__} {under.objectName()!r} in {type(under.window()).__name__} {under.window().windowTitle()!r}" if under is not None else "nothing of this program's"
            c.expect(False, f"the pointer over the Fit button within 5 s (at {at.x()}, {at.y()} there was {named})")
        press(K.Key_F1)
        c.expect(h.page == "action/timeline.zoom_fit", f"F1 over the Fit button: its command's page ({h.page})")
        text = h.view.toPlainText()
        c.expect(A.shown("ctrl+/") in text and "Timeline" in text and "timeline.zoom_fit" in text,
                 "with its keys, its panel and its name for scripts")
        QtGui.QCursor.setPos(cursor_was)

        print("== menus and the palette")
        menu = next(m for m in win.menuBar().findChildren(QtWidgets.QMenu) if m.title() == "&File")
        item = next(q for q, n in sh.menu_items if n == "project.window" and q.parent() is menu)
        win.menuBar().setActiveAction(menu.menuAction())  # as a click on File opens it
        until(menu.isVisible)
        # The pointer on the item, as a person's would be: the system's own pointer, left
        # elsewhere, can take the menu's chosen item away as it opens (Windows).
        QtGui.QCursor.setPos(menu.mapToGlobal(menu.actionGeometry(item).center()))
        settle(0.1)
        menu.setActiveAction(item)
        settle(0.1)
        press(K.Key_F1, to=menu)
        settle(0.2)
        c.expect(h.page == "action/project.window" and not menu.isVisible(), f"F1 in a menu: the chosen item's page, the menu closed ({h.page})")
        c.expect("**Menu:** File" in H.action_text(sh, "project.window"), "the page names its menu")
        c.expect("**Menu:** File ▸ Export" in H.action_text(sh, "frames.export_frame"), "down its submenus")
        sh.palette(sh.focused_panel())
        pal = sh.palette_popup
        until(pal.isVisible)
        QTest.keyClicks(pal.edit, "splice in")
        app.processEvents()
        first = pal.shown[0][1] if pal.shown else None
        press(K.Key_F1, to=pal.edit)
        settle(0.2)
        c.expect(first == "editbrain.splice_in" and h.page == "action/editbrain.splice_in" and not pal.isVisible(),
                 f"F1 in the palette: the chosen command's page ({first}, {h.page})")

        print("== your keys")
        sh.set_keymap({"changes": {**keymap_was, "timeline": {**keymap_was.get("timeline", {}), "ctrl+alt+j": "timeline.zoom_fit"}}})
        settle(0.2)
        h.open("panel/timeline")
        c.expect(A.shown("ctrl+alt+j") in h.view.toPlainText(), "a key put on a command shows on its panel's page at once")
        sh.set_keymap({"changes": keymap_was})
        settle(0.2)
        c.expect(A.shown("ctrl+alt+j") not in h.view.toPlainText(), "and goes again when taken off, the page showing")

        print("== search, links, back")
        A.run(A.Context(sh, sh.focused_panel()), "help.contents")
        settle(0.2)
        c.expect(h.page == "start" and app.focusWidget() is h.search, "Shift+F1's command: the contents, the search box ready")
        QTest.keyClicks(h.search, "trim")
        app.processEvents()
        top = h.tree.topLevelItem(0)
        found = [top.child(i).data(0, QtCore.Qt.ItemDataRole.UserRole) for i in range(top.childCount())] if top else []
        c.expect(found[:1] == ["task/trimming"] and "action/timeline.trim_left_1" in found,
                 f"search: the pages holding the word, a title holding it first ({found[:4]})")
        press(K.Key_Return, to=h.search)
        c.expect(h.page == "task/trimming", f"Enter opens the first ({h.page})")
        h.link(QtCore.QUrl("help:task/cutting"))
        c.expect(h.page == "task/cutting", "a link opens its page")
        h.back()
        c.expect(h.page == "task/trimming", "Back goes to the page before")
        h.forward()
        c.expect(h.page == "task/cutting", "Forward again")
        press(K.Key_Escape, to=h.search)
        c.expect(h.search.text() == "" and h.tree.topLevelItem(0).text(0) == "Getting started", "Escape in the search box clears it, the contents back")
        h.view.setFocus()
        settle(0.1)
        press(K.Key_Escape, to=h.view)
        settle(0.2)
        c.expect(sh.group_of("bins").currentWidget() is sh.widgets["bins"], "Escape from the page itself goes back")

        print("== from a script")
        A.ACTIONS["help.show"].fn(A.Context(sh, None), page="panel/bin")
        c.expect(h.page == "panel/bin", "help.show opens a page by its id")
        try:
            A.ACTIONS["help.show"].fn(A.Context(sh, None), page="nowhere")
            refused = None
        except RuntimeError as ex:
            refused = str(ex)
        c.expect(refused and "nowhere" in refused, f"an unknown page is refused ({refused})")
    finally:
        for s in shells:
            s.quit()
        prefs_back.put_back()
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
    print(f"Help check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
