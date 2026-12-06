"""One's own icons: files in the icons folder drawn instead of the built-in ones, which
always come back.

    .venv/bin/python python/user_icons_check.py --dir /tmp/icons

Offscreen, on the checks engine, with a config folder of its own (XDG_CONFIG_HOME and
XDG_DATA_HOME under --dir, so the user's own icons are never touched, nor on Linux their
trash; on Windows and macOS the system's own trash, which takes no folder of a program's,
gets the one test icon Use the built-in icon puts there):
- An SVG named as a drawing is drawn instead of it, currentColor in the theme's icon
  color; a PNG likewise; "<name>_on" for the lit drawing.
- Deleted, the built-in drawing is back; a file that can't be read is drawn built in and
  problems() says why; a file named as no drawing is listed as doing nothing.
- save_builtin writes every drawing into built-in/, which is never read; a saved one
  copied up draws as the built-in one does.
- The shell watches the folder: a file put in, changed or deleted is drawn so (or built
  in again) without a restart.
- Use the built-in icon (no asking) puts the file in the trash and the built-in one is
  drawn; the Icons window lists every drawing, yours or built in, and why one can't be read.
- A settings export holds one's own icons; importing it puts them back in place of
  others, Icons offered as a section.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import own_homes  # noqa: E402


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
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    own_homes(config=os.path.join(d, "config"), data=os.path.join(d, "data"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    c = Check()
    from PySide6 import QtGui, QtWidgets

    from editbrain.client import Engine
    from editbrain_shell import actions as A
    from editbrain_shell import icon_files as IF
    from editbrain_shell import icons as I
    from editbrain_shell import layout as L
    from editbrain_shell import settings_file as SF
    from editbrain_shell import theme as T
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    folder = I.icons_dir()
    c.expect(folder == os.path.join(d, "config", "editbrain", "icons"), f"the icons folder is the check's own ({folder})")
    theme = T.Theme()
    ink = QtGui.QColor(theme.colors[I.COLOURS["ink"]])

    def img(name, on=False):
        return I.pixmap(name, 24, theme, 1.0, on=on).toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)

    def same(x, y):
        return x.size() == y.size() and x.constBits().tobytes() == y.constBits().tobytes()

    def put(name, data):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb" if isinstance(data, bytes) else "w", encoding=None if isinstance(data, bytes) else "utf-8") as f:
            f.write(data)

    SQUARE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect x="2" y="2" width="20" height="20" fill="currentColor"/></svg>'

    print("== drawn instead, and back")
    builtin = img("editbrain.mark_in")
    put("mark_in.svg", SQUARE)
    I.reload()
    mine = img("editbrain.mark_in")
    px = mine.pixelColor(12, 12)
    c.expect(not same(mine, builtin) and (px.red(), px.green(), px.blue()) == (ink.red(), ink.green(), ink.blue()),
             f"an SVG of one's own is drawn, currentColor the theme's icon color ({px.name()} vs {ink.name()})")
    red = QtGui.QImage(48, 48, QtGui.QImage.Format.Format_ARGB32)
    red.fill(QtGui.QColor("#ff0000"))
    red.save(os.path.join(folder, "play.png"))
    I.reload()
    p = img("editbrain.play_stop").pixelColor(12, 12)
    c.expect((p.red(), p.green(), p.blue()) == (255, 0, 0), f"a PNG of one's own is drawn ({p.name()})")
    on_builtin = img("editbrain.gang", on=True)
    put("gang_monitors_on.svg", SQUARE)
    I.reload()
    c.expect(not same(img("editbrain.gang", on=True), on_builtin) and same(img("editbrain.gang"), I.pixmap("editbrain.gang", 24, T.Theme(), 1.0).toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32)),
             "<name>_on is drawn lit, the unlit one stays built in")
    os.remove(os.path.join(folder, "mark_in.svg"))
    I.reload()
    c.expect(same(img("editbrain.mark_in"), builtin), "deleted: the built-in drawing is back")
    put("mark_in.svg", "this is not an svg <<<")
    I.reload()
    bad = I.check_all(theme)
    c.expect(same(img("editbrain.mark_in"), builtin) and os.path.join(folder, "mark_in.svg") in bad, f"one that can't be read: drawn built in, and said why ({bad})")
    put("no_such_drawing.svg", SQUARE)
    I.reload()
    c.expect(I.unknown() == [os.path.join(folder, "no_such_drawing.svg")], f"one named as no drawing is listed as doing nothing ({I.unknown()})")
    for f in ("mark_in.svg", "no_such_drawing.svg", "gang_monitors_on.svg"):
        os.remove(os.path.join(folder, f))

    print("== the built-in set to copy from")
    out = I.save_builtin(theme)
    saved = sorted(os.listdir(out))
    I.reload()
    c.expect(out == os.path.join(folder, I.BUILTIN) and len(saved) == len(I.SVG) and "mark_in" not in I.mine(),
             f"every drawing saved into built-in/, none of them read ({len(saved)} of {len(I.SVG)})")
    shutil.copy(os.path.join(out, "mark_out.svg"), folder)
    I.reload()
    copied = img("editbrain.mark_out")
    os.remove(os.path.join(folder, "mark_out.svg"))
    I.reload()
    b = img("editbrain.mark_out")
    diff = sum(abs(x - y) for x, y in zip(copied.constBits().tobytes(), b.constBits().tobytes())) / max(1, copied.sizeInBytes())
    c.expect(diff < 2, f"a saved one copied up draws as the built-in one ({diff:.2f} a byte apart)")

    print("== the shell watches the folder")
    e = Engine(a.socket)
    e.set_preference("shell.layout", L.default())
    sh = Shell(e)
    try:
        for w in sh.windows:
            w.show()

        def settle(secs):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        settle(1.0)
        drawn = []
        was = I.reload
        I.reload = lambda: (drawn.append(1), was())  # the shell reads the folder again
        put("mark_in.svg", SQUARE)
        settle(1.5)
        c.expect(drawn and "mark_in" in I.mine() and not same(I.pixmap("editbrain.mark_in", 24, sh.theme, 1.0).toImage().convertToFormat(QtGui.QImage.Format.Format_ARGB32), builtin),
                 f"a file put in is drawn without a restart ({len(drawn)} redraws)")
        n = len(drawn)
        os.remove(os.path.join(folder, "mark_in.svg"))
        settle(1.5)
        c.expect(len(drawn) > n and "mark_in" not in I.mine(), "deleted: drawn built in again")
        put("mark_in.svg", SQUARE)
        settle(1.5)
        n = len(drawn)
        put("mark_in.svg", "broken <<<")
        settle(1.5)
        said = sh.status_text() if hasattr(sh, "status_text") else ""
        c.expect(len(drawn) > n and os.path.join(folder, "mark_in.svg") in I.problems(), f"changed to one that can't be read: built in, and said ({said[:80]})")

        print("== Use the built-in icon, and the Icons window")
        put("mark_in.svg", SQUARE)
        settle(1.5)
        ctx = A.Context(sh, None)
        gone = A.ACTIONS["shell.icons_use_builtin"].fn(ctx, names=["mark_in"], ask=False)
        if os.name == "nt":
            # Windows always has a trash (the Recycle Bin), which Qt moves to: there is no
            # "no trash here" to set up, so the file is looked for in the bin.
            from check_media import recycle_bin_items
            binned = [w for w in recycle_bin_items(folder).values() if os.path.normcase(w) == os.path.normcase(os.path.join(folder, "mark_in.svg"))]
            c.expect(gone == [os.path.join(folder, "mark_in.svg")] and not os.path.exists(gone[0]) and "mark_in" not in I.mine() and binned,
                     f"the file in the Recycle Bin, built in drawn ({gone}, {len(binned)} in the bin)")
        elif sys.platform == "darwin":
            # macOS always has a trash too (Finder's, which Qt moves to whatever the XDG
            # folders say): no "no trash here" to set up. Where it went the shell keeps
            # (icon_files.TRASHED); it is taken out of the Trash again when the check ends.
            aside = os.path.join(folder, I.REMOVED)
            went = IF.TRASHED[-1:] if IF.TRASHED else []
            c.expect(gone == [os.path.join(folder, "mark_in.svg")] and not os.path.exists(gone[0]) and "mark_in" not in I.mine()
                     and not os.path.exists(aside) and went and os.path.isfile(went[0]) and (os.sep + ".Trash") in went[0],
                     f"the file in Finder's Trash, built in drawn ({gone}; {went})")
        else:
            aside = os.path.join(folder, I.REMOVED)
            c.expect(gone == [os.path.join(folder, "mark_in.svg")] and not os.path.exists(gone[0]) and "mark_in" not in I.mine()
                     and os.listdir(aside) == ["mark_in.svg"], f"no trash here (no data folder): the file kept in removed/, built in drawn ({gone})")
            os.makedirs(os.path.join(d, "data"))
            put("mark_in.svg", SQUARE)
            I.reload()
            A.ACTIONS["shell.icons_use_builtin"].fn(ctx, names=["mark_in"], ask=False)
            trash = os.path.join(d, "data", "Trash", "files")
            c.expect("mark_in" not in I.mine() and os.path.isdir(trash) and os.listdir(trash) == ["mark_in.svg"], "with a trash: the file in the trash")
        put("mark_out.svg", "broken <<<")
        put("play.png", b"not a png")
        I.reload()
        win = IF.IconsWindow(ctx)
        rows = {win.list.topLevelItem(i).text(1): win.list.topLevelItem(i).text(2) for i in range(win.list.topLevelItemCount())}
        c.expect(len(rows) == len(set(I.ICONS.values())) and rows.get("mark_in") == "built in" and rows.get("play", "").startswith("yours can't be read")
                 and rows.get("mark_out", "").startswith("yours can't be read"), f"the Icons window lists every drawing, and why one can't be read ({len(rows)}; play: {rows.get('play')})")
        red.save(os.path.join(folder, "play.png"))
        I.reload()
        win.fill()
        rows = {win.list.topLevelItem(i).text(1): win.list.topLevelItem(i).text(2) for i in range(win.list.topLevelItemCount())}
        c.expect(rows.get("play") == "yours: play.png", f"and one of yours ({rows.get('play')})")
        win.deleteLater()
        os.remove(os.path.join(folder, "mark_out.svg"))
        I.reload()

        print("== in a settings file")
        data = SF.gather(ctx)
        c.expect(set(data["icons"]) == {"play.png"} and "png" in data["icons"]["play.png"], f"an export holds one's own icons ({sorted(data['icons'])})")
        c.expect("Icons" in SF.sections(e, data), f"Icons offered on import ({list(SF.sections(e, data))})")
        os.remove(os.path.join(folder, "play.png"))
        put("stop.svg", SQUARE)
        I.reload()
        got = SF.take(ctx, data, ["Icons"])
        problems = got["problems"]
        os.remove(got["backup"])  # (the settings as they were, kept by the import)
        settle(1.0)
        c.expect(not problems and sorted(I.mine()) == ["play"] and img("editbrain.play_stop").pixelColor(12, 12).red() == 255,
                 f"imported: the file's icons in place of the ones there ({sorted(I.mine())}, {problems})")
    finally:
        sh.quit()
        if sys.platform == "darwin":
            from check_media import empty_trashed, trashed_said
            empty_trashed(trashed_said(IF.TRASHED))  # what it put in Finder's Trash, taken out
    print("User icons check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
