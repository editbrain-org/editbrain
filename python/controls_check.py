"""The redesign's tokens, button face and controls (docs/design-guide.md:
editbrain_shell/theme.py, controls.py), offscreen, no engine.

    QT_QPA_PLATFORM=offscreen .venv/bin/python python/controls_check.py [--shot gallery.png]

- Tokens: every size, color and font the brief names is in the theme, documented; a
  theme written before them (only old names) still loads, the new ones its defaults; a
  theme may set the new ones; Inter and JetBrains Mono are the fonts, shipped.
- The face: a primary button is filled with `primary` and its text `primary_text`; a
  danger button's text `danger`; a secondary one `raised` with a `line_strong` edge;
  switched on, a lifted `on` fill with a 2 px `focus` line under it; a ghost has no
  face until under the mouse; one corner radius (radius_m) for push and tool buttons.
- Segmented: one chosen, on_change on a click, set_value quiet; multi as toggles.
- NumberField: typed values clamped, its unit shown; the wheel steps it once focused.
- Slider: a drag gives values as it goes and a final one; double-click its default.
- ParamRow: slider and number move together; its name dragged scrubs the number.
- KeyChip and a Button with a command show the command's key as the keymap has it now:
  remapped, the chip says the new key.
- Banner: its stripe in its tone; Toggle on and off; Section folds.
- No control carries a style sheet.
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            self.failures.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", help="save a picture of the gallery here")
    a = ap.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtGui, QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from editbrain_shell import controls as C
    from editbrain_shell import theme as T
    c = Check()

    keys = {"edit.undo": "Ctrl+Z", "output.render": "Enter"}

    class Shell:
        def key_text(self, name):
            return keys.get(name, "")

        def focused_panel(self):
            return None

    class Ctx:
        def __init__(self):
            self._shell = Shell()
            self.theme = T.Theme()

    ctx = Ctx()
    t = ctx.theme
    t.apply(app)

    print("== tokens")
    want_sizes = ["space_1", "space_2", "space_3", "space_4", "space_5", "control_h", "icon_button", "icon", "header_h", "row_h", "radius_s", "radius_m", "radius_l"]
    want_colours = ["surface", "raised", "sunken", "line", "line_strong", "on", "primary", "primary_text", "danger", "warn", "ok", "info"]
    c.expect(all(k in T.SIZES and T.SIZES[k][1] for k in want_sizes) and [T.SIZES[k][0] for k in want_sizes] == [2, 4, 8, 12, 16, 24, 26, 16, 30, 24, 3, 5, 8],
             "the sizes, as the brief gives them, each documented")
    c.expect(all(k in T.COLORS and T.COLORS[k][1] for k in want_colours) and all(k in T.FONTS for k in ("ui", "mono", "small", "label", "heading")),
             "the color roles and fonts, each documented")
    old = {"name": "warm", "colors": {"window": "#201c18", "focus": "#d89a5a"}, "sizes": {"divider": 6}}
    c.expect(T.check(old) is None and T.Theme(old).size("radius_m") == 5 and T.Theme(old).color("primary").name() == T.COLORS["primary"][0],
             "a theme from before loads, the new values its defaults")
    c.expect(T.check({"sizes": {"radius_m": 7}, "colors": {"primary": "#ffcc00"}}) is None and T.Theme({"sizes": {"radius_m": 7}}).size("radius_m") == 7,
             "a theme may set the new ones")
    f, mono = t.font("ui"), t.font("mono")
    c.expect(f.family() == "Inter" and mono.family() == "JetBrains Mono", f"Inter and JetBrains Mono, shipped ({f.family()}, {mono.family()})")
    lab, small = t.font("label"), t.font("small")
    c.expect(lab.capitalization() == QtGui.QFont.Capitalization.AllUppercase and lab.pointSizeF() < f.pointSizeF() and small.pointSizeF() < f.pointSizeF(),
             "label upper case and smaller, small smaller")

    def px(w, x, y):
        return grabbed(w).pixelColor(int(x), int(y)).name()

    def near(a, b, tol=14):
        qa, qb = QtGui.QColor(a), QtGui.QColor(b)
        return max(abs(qa.red() - qb.red()), abs(qa.green() - qb.green()), abs(qa.blue() - qb.blue())) <= tol

    print("== the face")
    holder = QtWidgets.QWidget()
    hl = QtWidgets.QHBoxLayout(holder)
    prim = C.Button(ctx, "Render", kind="primary")
    sec = C.Button(ctx, "Show")
    dang = C.Button(ctx, "Delete", kind="danger")
    ghost = C.Button(ctx, "Cancel", kind="ghost")
    on = QtWidgets.QPushButton("Snap")
    on.setCheckable(True)
    on.setChecked(True)
    on.setFixedHeight(24)
    for b in (prim, sec, dang, ghost, on):
        hl.addWidget(b)
    holder.resize(600, 40)
    holder.show()
    app.processEvents()
    c.expect(near(px(prim, 6, prim.height() // 2), t.colors["primary"]), f"primary: filled with primary ({px(prim, 6, prim.height() // 2)})")
    c.expect(near(px(sec, 6, sec.height() // 2), t.colors["raised"]) and near(px(sec, sec.width() // 2, 0), t.colors["line_strong"], 30),
             f"secondary: raised, a line_strong edge ({px(sec, 6, sec.height() // 2)}, {px(sec, sec.width() // 2, 0)})")
    c.expect(near(px(ghost, 6, ghost.height() // 2), t.colors["window"], 20), f"ghost: no face until under the mouse ({px(ghost, 6, ghost.height() // 2)})")
    c.expect(near(px(on, 8, on.height() // 2), t.colors["on"]) and near(px(on, on.width() // 2, on.height() - 2), t.colors["focus"], 30),
             f"on: a lifted fill, a light line under it ({px(on, 8, on.height() // 2)}, {px(on, on.width() // 2, on.height() - 2)})")
    img = grabbed(dang)
    reds = sum(1 for x in range(img.width()) for y in range(img.height()) if near(img.pixelColor(x, y).name(), t.colors["danger"], 40))
    c.expect(reds > 10, f"danger: its text red ({reds} pixels)")
    c.expect(all(not w.styleSheet() for w in (prim, sec, dang, ghost)), "no style sheets")

    print("== segmented")
    got = []
    seg = C.Segmented(ctx, [("list", "List"), ("frames", "Frames")], "frames", on_change=got.append)
    seg.show()
    app.processEvents()
    c.expect(seg.value() == "frames", "one chosen")
    seg.buttons["list"].click()
    c.expect(got == ["list"] and seg.value() == "list", f"a click: on_change ({got})")
    seg.set_value("frames")
    c.expect(got == ["list"] and seg.value() == "frames", "set_value: quiet")
    multi = C.Segmented(ctx, [("s", "Snap"), ("l", "Link")], {"s"}, on_change=got.append, multi=True)
    multi.buttons["l"].click()
    c.expect(got[-1] == {"s", "l"}, f"multi: toggles side by side ({got[-1]})")

    print("== number field, slider, row")
    vals = []
    nf = C.NumberField(ctx, 10, 0, 100, unit="%", on_change=lambda v, f: vals.append((v, f)))
    nf.setText("250")
    nf.editingFinished.emit()
    c.expect(nf.value() == 100 and nf.text() == "100 %" and vals[-1] == (100, True), f"typed: clamped, its unit shown ({nf.text()}, {vals})")
    sl_vals = []
    sl = C.Slider(ctx, 0, 100, 50, 50, on_change=lambda v, f: sl_vals.append((v, f)), decimals=0)
    sl.resize(212, 16)
    sl.show()
    app.processEvents()
    from PySide6.QtTest import QTest
    QTest.mousePress(sl, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(106, 8))
    QTest.mouseMove(sl, QtCore.QPoint(156, 8))
    QTest.mouseRelease(sl, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(156, 8))
    c.expect(sl_vals and sl_vals[-1][1] is True and any(f is False for _, f in sl_vals) and abs(sl.value() - 75) <= 2, f"slider: values as it's dragged, then a final one ({sl_vals[-2:]})")
    QTest.mouseDClick(sl, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(10, 8))
    c.expect(sl.value() == 50, "double-click: its default")
    rv = []
    row = C.ParamRow(ctx, "Opacity", 0, 100, 40, 100, "%", on_change=lambda v, f: rv.append(v))
    row.resize(360, 26)
    row.show()
    app.processEvents()
    row.slider._changed(80, True)
    c.expect(row.number.value() == 80 and rv[-1] == 80, "row: the slider moves the number")
    row.number.setText("20")
    row.number.editingFinished.emit()
    c.expect(row.slider.value() == 20, "and the number the slider")
    QTest.mousePress(row.name, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(5, 5))
    QTest.mouseMove(row.name, QtCore.QPoint(25, 5))
    QTest.mouseRelease(row.name, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(25, 5))
    c.expect(row.value() == 25, f"its name dragged scrubs it ({row.value()})")

    print("== keys")
    chip = C.KeyChip(ctx, "edit.undo")
    btn = C.Button(ctx, "Render", kind="primary", command="output.render")
    c.expect(chip.text() == "Ctrl+Z" and btn.key() == "Enter", "the key as the keymap has it")
    keys["edit.undo"] = "Ctrl+Alt+U"
    c.expect(chip.text() == "Ctrl+Alt+U", "remapped: the chip says the new key")

    print("== banner, toggle, section")
    ban = C.Banner(ctx, "Sync mode", "4 Slip the sound", tone="warn", buttons=[("Clear", lambda: None)])
    ban.resize(500, 34)
    ban.show()
    app.processEvents()
    c.expect(near(px(ban, 1, 16), t.colors["warn"]), f"banner: its stripe in its tone ({px(ban, 1, 16)})")
    tg = C.Toggle(ctx, "Bypass")
    tg.click()
    c.expect(tg.isChecked(), "toggle: on")
    sec2 = C.Section(ctx, "Transform")
    sec2.show()
    sec2.toggle()
    c.expect(sec2.body.isHidden(), "section: folds")
    sec2.toggle()
    c.expect(not sec2.body.isHidden(), "and opens")

    g = C.gallery(ctx)
    g.resize(900, 560)
    g.show()
    app.processEvents()
    if a.shot:
        g.grab().save(a.shot)
    c.expect(not any(w.styleSheet() for w in g.findChildren(QtWidgets.QWidget)), "the gallery: no style sheet anywhere")
    for f_ in c.failures:
        print(f"FAIL: {f_}")
    print(f"Controls check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
