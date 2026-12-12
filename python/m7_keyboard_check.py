"""M7 bins track, part 6: the keymap editor.

    .venv/bin/python python/m7_keyboard_check.py --dir /tmp/m7k

The keymap is kept as its changes over the default keys: a keymap kept whole (as
before) is taken as its changes, and a key the defaults gained since reaches it. The
shell in this process opens the Keyboard panel from its action. A command dropped on a
key of the picture is put there, in the layer and section shown, and the key runs it at
once; a key used in the same section asks first; a key dragged onto another moves; a
key taken off runs nothing; in a panel's section, the Anywhere keys show under its own.
Undo and redo there step through the keymap's changes, not the project's. The list
finds by name and by keys pressed, and a row double-clicked takes the next keys pressed,
whatever they run in the shell. Modifiers held show their layer. Number pad keys and
shifted punctuation are named by their keys.
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    Q, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            if test():  # before the events: what is there at once counts as at once
                return (time.perf_counter() - t0) * 1e3
            app.processEvents()
            time.sleep(0.005)
        return None

    def settle(secs=0.3):
        until(lambda: False, secs)

    def kept():
        return e.preferences("shell.keymap").get("shell.keymap")

    sh = None
    try:
        print("== key names")

        def name(key, mods=M.NoModifier, scan=0, text=""):
            return A.key_name(QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, mods, scan, 0, 0, text))

        got = [name(Q.Key_1, M.KeypadModifier), name(Q.Key_Enter, M.KeypadModifier), name(Q.Key_Plus, M.KeypadModifier | M.ControlModifier),
               name(Q.Key_BraceLeft, M.ShiftModifier, 34, "{"), name(Q.Key_Return), name(Q.Key_1)]
        c.expect(got == ["num1", "numenter", "ctrl+numplus", "shift+[", "enter", "1"],
                 f"number pad keys are their own, and shifted punctuation is named by its key: {got}")

        print("== kept as changes")
        old = json.loads(json.dumps(A.DEFAULT))  # a keymap kept whole, before the defaults had Alt+S
        del old["anywhere"]["alt+s"]
        old["anywhere"]["p"] = "editbrain.go_to_start"
        e.set_preference("shell.keymap", old)
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        km = kept()
        c.expect(km == {"changes": {"anywhere": {"p": "editbrain.go_to_start"}}}, f"a keymap kept whole is kept as its changes from then on: {km}")
        c.expect(sh.keymap["anywhere"].get("alt+s") == "bin.subclip", "a key the defaults gained since reaches it")
        c.expect(sh.keymap.get("bin", {}).get("ctrl+g") == "bin.stack", "and a panel's own keys are in the keys in use")
        c.expect(e.preferences("shell.keys").get("shell.keys") == sh.keymap, "the keys in use are there for scripts to read")

        print("== the Keyboard panel")
        sh.focus("timeline")
        A.run(A.Context(sh, sh.focused_panel()), "shell.keyboard")
        until(lambda: "keyboard" in sh.widgets and sh.widgets["keyboard"].instance is not None)
        kb = sh.widgets["keyboard"].instance
        c.expect(kb is not None and sh.focused == "keyboard", "Keymap editor… opens the Keyboard panel as a tab, focused")
        pic = kb.picture
        sh.windows[0].resize(1800, 1000)
        settle(0.3)
        kb.set_layer("ctrl+shift")
        K = sys.modules[type(kb).__module__]
        rect = next(pic.rect_of(k) for k in K.KEYS if k[0] == "p")
        md = QtCore.QMimeData()
        md.setData(K.ACTION_MIME, b"editbrain.go_to_end")
        drop = QtGui.QDropEvent(rect.center(), QtCore.Qt.DropAction.CopyAction, md, QtCore.Qt.MouseButton.LeftButton, M.NoModifier)
        t0 = time.perf_counter()
        pic.dropEvent(drop)
        ms = until(lambda: sh.keymap["anywhere"].get("ctrl+shift+p") == "editbrain.go_to_end")
        c.expect(ms is not None and ms < 100, f"a command dropped on P in the Ctrl+Shift layer is put on Ctrl+Shift+P and the shell has it ({ms and round(ms)} ms)")
        c.expect(kept()["changes"]["anywhere"].get("ctrl+shift+p") == "editbrain.go_to_end", "kept as a change")
        sh.focus("timeline")
        e.seek_frame(5)
        settle(0.1)
        QtTest.QTest.keyClick(sh.windows[0], Q.Key_P, M.ControlModifier | M.ShiftModifier)
        end = e.status().end_frame
        ok = until(lambda: e.status().frame >= end - 1, 1.0)
        c.expect(ok is not None, f"and the key runs it at once (frame {e.status().frame}, end {end})")

        print("== clashes, moves, taking off")
        kb.set_layer("")
        sh.answers = [None]
        kb.bind("i", "editbrain.mark_out")
        c.expect(sh.keymap["anywhere"]["i"] == "editbrain.mark_in", "a key used in the same section asks first; canceled, it stays")
        sh.answers = ["replace"]
        kb.bind("i", "editbrain.mark_out")
        c.expect(until(lambda: sh.keymap["anywhere"]["i"] == "editbrain.mark_out") is not None, "replaced, it changes")
        kb.move("ctrl+shift+p", "ctrl+shift+o")
        c.expect(until(lambda: "ctrl+shift+p" not in sh.keymap["anywhere"] and sh.keymap["anywhere"].get("ctrl+shift+o") == "editbrain.go_to_end") is not None,
                 "a key moved onto another leaves its first key")
        kb.unbind("g")
        c.expect(until(lambda: "g" not in sh.keymap["anywhere"]) is not None and kept()["changes"]["anywhere"].get("g", ...) is None,
                 "a key taken off is kept as taken off")
        sh.focus("timeline")
        e.set_marks(seq, mark_in=10 * F)
        settle(0.1)
        QtTest.QTest.keyClick(sh.windows[0], Q.Key_G)
        settle(0.2)
        c.expect(e.marks(seq)[0] == 10 * F, f"G clears nothing now ({e.marks(seq)})")
        kb.reset("g")
        c.expect(until(lambda: sh.keymap["anywhere"].get("g") == "editbrain.clear_marks") is not None and "g" not in kept()["changes"].get("anywhere", {}),
                 "reset, the key is the default's again and no change is kept")

        print("== a key put Anywhere takes it from a panel's default")
        c.expect(A.defaults()["timeline"].get("]") == "timeline.side_in" and "p" not in sh.keymap["timeline"],
                 f"P, put Anywhere at the start, is no longer the timeline's own ({sh.keymap['timeline'].get('p')})")
        said = []
        was_say = sh.say
        sh.say = lambda text, *a_, **k_: (said.append(text), was_say(text, *a_, **k_))[1]
        kb.bind("]", "editbrain.next_edit")
        ok = until(lambda: sh.keymap["anywhere"].get("]") == "editbrain.next_edit" and "]" not in sh.keymap["timeline"])
        c.expect(ok is not None and A.binding(sh.keymap, "timeline", "]") == "editbrain.next_edit", f"] put Anywhere: with the timeline focused it runs that too ({A.binding(sh.keymap, 'timeline', ']')})")
        c.expect(any("takes the key from" in t and "Timeline" in t for t in said), f"and the status bar names what lost its key ({said[-1:]})")
        sh.say = was_say
        kb.bind("]", "timeline.side_in", section="timeline")
        ok = until(lambda: sh.keymap["timeline"].get("]") == "timeline.side_in")
        c.expect(ok is not None and sh.keymap["anywhere"].get("]") == "editbrain.next_edit" and kept()["changes"].get("timeline", {}).get("]") == "timeline.side_in",
                 "put back on the timeline by hand, the timeline keeps it, Anywhere as set")
        kb.unbind("]", section="timeline")
        kb.unbind("]", section="anywhere")
        until(lambda: "]" not in sh.keymap["anywhere"])

        print("== a panel's section")
        kb.set_section("bin")
        own, under = kb.at("i")
        c.expect(own is None and under == "editbrain.mark_out", f"in the Bin section, the Anywhere key shows under it ({own}, {under})")
        kb.set_layer("ctrl")
        own, under = kb.at("g")
        c.expect(own == "bin.stack", f"and its own keys show ({own})")
        kb.set_layer("")
        kb.bind("f8", "bin.stack")
        c.expect(until(lambda: sh.keymap["bin"].get("f8") == "bin.stack") is not None and "f8" not in sh.keymap["anywhere"], "a key put there is the Bin panel's alone")
        img = pic.grab()
        c.expect(not img.isNull() and img.width() > 500, f"the picture draws ({img.width()}x{img.height()})")

        print("== undo here")
        before = e.project()["undo"]
        steps = len(kb.past)
        sh.focus("keyboard")
        sh.windows[0].activateWindow()
        pic.setFocus()
        until(lambda: app.focusWidget() is pic)
        QtTest.QTest.keyClick(pic, Q.Key_Z, M.ControlModifier)
        c.expect(until(lambda: "f8" not in sh.keymap["bin"]) is not None and len(kb.past) == steps - 1, "Ctrl+Z in the panel takes back the last keymap change")
        c.expect(e.project()["undo"] == before, "and not the project's")
        QtTest.QTest.keyClick(pic, Q.Key_R, M.ControlModifier)
        c.expect(until(lambda: sh.keymap["bin"].get("f8") == "bin.stack") is not None, "Ctrl+R puts it back")

        print("== holding modifiers")
        QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, Q.Key_Control, M.NoModifier))
        QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, Q.Key_Shift, M.ControlModifier))
        c.expect(kb.layer() == "ctrl+shift", f"Ctrl and Shift held show their layer ({kb.layer()!r})")
        QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyRelease, Q.Key_Shift, M.ControlModifier | M.ShiftModifier))
        QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyRelease, Q.Key_Control, M.ControlModifier))
        c.expect(kb.layer() == "", f"let go, the layer chosen shows again ({kb.layer()!r})")

        print("== the list")
        kb.set_section("anywhere")
        kb.show_list()
        kb.find_key("ctrl+z")
        rows = kb.list_rows
        c.expect(rows and all(k == "ctrl+z" for _, _, k in rows) and {(n, s) for n, s, _ in rows} >= {("editbrain.undo", "anywhere"), ("keyboard.undo", "keyboard")},
                 f"keys pressed find what is on them in every section: {[(n, s) for n, s, _ in rows]}")
        kb.search.setProperty("key", None)
        kb.search.setText("go to end")
        c.expect(any(n == "editbrain.go_to_end" for n, _, _ in kb.list_rows), "typing finds by name")
        row = next(i for i, (n, s, k) in enumerate(kb.list_rows) if n == "editbrain.go_to_end" and k == "end")
        sh.windows[0].activateWindow()
        kb.press_for(row)
        until(lambda: app.focusWidget() is kb.catcher)
        c.expect(kb.catcher.isVisible() and app.focusWidget() is kb.catcher, "double-clicked, a row waits for keys")
        sh.answers = ["replace"]
        QtTest.QTest.keyClick(kb.catcher, Q.Key_K, M.ControlModifier)
        until(lambda: sh.keymap["anywhere"].get("ctrl+k") == "editbrain.go_to_end")
        pal = sh.palette_popup.isVisible()
        c.expect(not pal and sh.keymap["anywhere"].get("ctrl+k") == "editbrain.go_to_end" and "end" not in sh.keymap["anywhere"],
                 f"Ctrl+K pressed there goes on the row (the palette not opened: {not pal}), in place of End")

        print("== reset all")
        sh.answers = ["reset"]
        kb.reset_all()
        c.expect(until(lambda: sh.keymap == A.applied({})) is not None and kept() == {"changes": {}} and sh.keymap == A.applied({}), "Reset all asks, then every key is the default's")

        print("== another program's keys, and the keys in a file")
        ctx = A.Context(sh, sh.focused_panel())
        A.run(ctx, "shell.keys_premiere")
        settle(0.3)
        c.expect(kept() == {"base": "premiere", "changes": {}} and sh.keymap["anywhere"].get(",") == "editbrain.splice_in" and "," not in sh.keymap["timeline"]
                 and sh.keymap["anywhere"].get("v") == "timeline.tool_arrow" and sh.keymap == A.applied({}),
                 "Premiere-style keys: kept as the keymap's preset, in use at once (, splices in, V is the arrow)")
        c.expect(kb.defaults["anywhere"].get(",") == "editbrain.splice_in" or A.defaults()["anywhere"].get(",") == "editbrain.splice_in", "the editor's defaults are that preset's")
        A.run(ctx, {"action": "shell.set_keymap", "args": {"changes": {"anywhere": {"g": "editbrain.go_to_end"}}}})
        settle(0.2)
        c.expect(kept() == {"base": "premiere", "changes": {"anywhere": {"g": "editbrain.go_to_end"}}}, "a key changed is a change over that preset")
        import tempfile
        path = os.path.join(tempfile.mkdtemp(prefix="keys-"), "mine.editbrain-keys")
        A.run(ctx, {"action": "shell.export_keymap", "args": {"path": path}})
        A.run(ctx, "shell.keys_resolve")
        settle(0.3)
        named = e.preferences("shell.keymaps").get("shell.keymaps") or {}
        c.expect(kept() == {"base": "resolve", "changes": {}} and named.get("My Premiere keys") == {"base": "premiere", "changes": {"anywhere": {"g": "editbrain.go_to_end"}}}
                 and sh.keymap["anywhere"].get("f9") == "editbrain.splice_in" and "g" not in sh.keymap["anywhere"],
                 f"on to Resolve-style keys, the keys changed by hand are kept by name first ({sorted(named)})")
        A.run(ctx, "shell.keys_avid")
        settle(0.3)
        c.expect(kept() == {"changes": {}} and sh.keymap["anywhere"].get("v") == "editbrain.splice_in", "and back to Avid-style keys")
        A.run(ctx, {"action": "shell.import_keymap", "args": {"path": path}})
        settle(0.3)
        named = e.preferences("shell.keymaps").get("shell.keymaps") or {}
        c.expect(kept() == {"base": "premiere", "changes": {"anywhere": {"g": "editbrain.go_to_end"}}} and sh.keymap["anywhere"].get("g") == "editbrain.go_to_end"
                 and named.get("Before import") == {"changes": {}}, "keys exported to a file come back from it, preset and changes, the keys there were kept as Before import")
        with open(path, "w") as f:
            f.write('{"editbrain": "keys", "base": "final cut", "changes": {}}')
        A.run(ctx, {"action": "shell.import_keymap", "args": {"path": path}})
        settle(0.2)
        c.expect(kept().get("base") == "premiere" and sh.keymap["anywhere"].get("g") == "editbrain.go_to_end", "a file that is not a keymap there can be is refused, the keys left")
        A.run(ctx, {"action": "shell.set_keymap", "args": {"changes": {}, "base": "avid"}})
        e.set_preference("shell.keymaps", remove=True)
        settle(0.3)
        c.expect(kept() == {"changes": {}} and sh.keymap == A.applied({}), "set by script with its preset named, Avid's again")
        kb.show_keyboard()
        sh.focus("timeline")
        sh.save()
        settle(0.3)
        lay = e.preferences(LAYOUT).get(LAYOUT)
        panel = next((p for p in L.panels(lay) if p["kind"] == "keyboard"), None)
        c.expect(panel is not None, "the panel is kept in the layout")
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7 keyboard check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
