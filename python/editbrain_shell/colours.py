"""The interface's colors, changed in the Settings window: every named color of the
theme (theme.py) with a swatch to pick it, what it colors, and a way back to the usual.

A change is kept in a theme file of the user's own (~/.config/editbrain/themes): the
theme in use if it is one, else "My colors", made from the theme in use and chosen at
once. The built-in theme never changes. Colors of the user's own mixing, kept in the
picker's custom colors, are kept in the "shell.custom_colours" preference."""

import json
import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX

from . import theme as T

# The colors offered for tracks and clips, the rainbow then gray: (name, "#rrggbb").
SWATCHES = ((TX.tr_later("Red"), "#b85450"), (TX.tr_later("Orange"), "#c07a3a"), (TX.tr_later("Yellow"), "#b8a23a"), (TX.tr_later("Green"), "#5a8a4a"),
            (TX.tr_later("Teal"), "#3f8a86"), (TX.tr_later("Blue"), "#4a6a9c"), (TX.tr_later("Purple"), "#7a5a9c"), (TX.tr_later("Pink"), "#a85a8a"), (TX.tr_later("Gray"), "#6a6a6a"))

CUSTOM_COLOURS = "shell.custom_colours"  # preference: the color picker's custom colors, ["#rrggbb", ...]
MINE = TX.tr_later("My colors")  # the name a theme of your own is first given


def pretty(name):
    return name.replace("_", " ").replace("colour", "color").capitalize()  # a theme name is kept as it is; shown spelled as the rest is


def own_file(shell):
    """The file of the theme in use, if it is the user's own (a file), else None."""
    return shell.theme_file if shell.theme_file and os.path.isfile(shell.theme_file) else None


def theme_names():
    d = T.themes_dir()
    return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json")) if os.path.isdir(d) else []


def free_name(base):
    names = set(theme_names())
    if base not in names:
        return base
    n = 2
    while f"{base} {n}" in names:
        n += 1
    return f"{base} {n}"


def write(name, theme):
    """Keep a theme as a file of the user's own; its path."""
    problem = T.check(theme)
    if problem:
        raise ValueError(problem)
    os.makedirs(T.themes_dir(), exist_ok=True)
    path = os.path.join(T.themes_dir(), f"{name}.json")
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(theme, f, indent=2)
    os.replace(tmp, path)
    return path


def current(shell):
    """What the theme in use names of its own: {"name", "colors", "fonts", "sizes"}."""
    path = own_file(shell)
    if path:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    v = shell.engine.preferences(T.THEME).get(T.THEME)
    return dict(v) if isinstance(v, dict) else {}


def set_colour(shell, name, value):
    """Color `name` set to `value` ("#rrggbb"), or back to the usual (None), kept in the
    user's own theme (made, as "My colors", if the one in use is not theirs). Returns the
    theme's name."""
    if name not in T.COLORS:
        raise ValueError(TX.tr("no color {name}", name=repr(name)))
    theme = current(shell)
    colors = dict(theme.get("colors") or {})
    if value is None or value.lower() == T.COLORS[name][0].lower():
        colors.pop(name, None)
    else:
        if not QtGui.QColor.isValidColorName(value):
            raise ValueError(TX.tr("{value} is not a color", value=repr(value)))
        colors[name] = QtGui.QColor(value).name()
    theme["colors"] = colors
    path = own_file(shell)
    if path:
        theme_name = os.path.basename(path)[:-5]
        write(theme_name, theme)
        shell.load_theme()
    else:
        theme_name = free_name(TX.tr(MINE))
        theme["name"] = theme_name
        write(theme_name, theme)
        shell.engine.set_preference(T.THEME, theme_name)  # the shell loads it on the preference's event
        shell.load_theme(theme_name)
    return theme_name


def save_as(shell, name):
    """The theme in use kept as a new theme of the user's own called `name`, and used."""
    name = name.strip()
    why = shell.engine.check_file_name(name)["refused"] if name else TX.tr("a theme's name can't be empty")
    if why:
        raise ValueError(why)
    if name == "dark" or name in theme_names():
        raise ValueError(TX.tr("there is a theme {name} already", name=repr(name)))
    theme = current(shell)
    theme["name"] = name
    write(name, theme)
    shell.engine.set_preference(T.THEME, name)
    shell.load_theme(name)
    return name


def all_usual(shell):
    """Every color of the user's theme back to the usual (its fonts and sizes kept)."""
    path = own_file(shell)
    if not path:
        return
    theme = current(shell)
    theme["colors"] = {}
    write(os.path.basename(path)[:-5], theme)
    shell.load_theme()


class Editor(QtWidgets.QWidget):
    """The colors: a filter, the theme they are kept in (with Save as and Back to the
    usual), and a line a color: its swatch (click to pick), its name and what it
    colors, its value, and a way back to the usual when it is not."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.previewing = None  # (name, the value before) while the picker is open
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QtWidgets.QHBoxLayout()
        self.kept = QtWidgets.QLabel()
        top.addWidget(self.kept, 1)
        self.save_button = QtWidgets.QPushButton(TX.tr("Save as a new theme…"))
        self.save_button.clicked.connect(lambda: self.save_as())
        top.addWidget(self.save_button)
        self.usual_button = QtWidgets.QPushButton(TX.tr("All back to the usual"))
        self.usual_button.clicked.connect(lambda: self.run(all_usual, self.shell))
        top.addWidget(self.usual_button)
        lay.addLayout(top)
        self.filter = QtWidgets.QLineEdit(placeholderText=TX.tr("Find a color (level, pan, waveform…)"))
        self.filter.textChanged.connect(self.show_matching)
        lay.addWidget(self.filter)
        grid_host = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(grid_host)
        self.grid.setContentsMargins(0, 4, 0, 0)
        self.grid.setColumnStretch(1, 1)
        self.lines = {}
        for i, (name, (_, doc)) in enumerate(T.COLORS.items()):
            sw = QtWidgets.QToolButton()
            sw.setFixedSize(QtCore.QSize(44, 22))
            sw.setToolTip(TX.tr("Pick the color for: {what}", what=TX.tr(doc)))
            sw.clicked.connect(lambda _=False, name=name: self.pick(name))
            label = QtWidgets.QLabel(f"<b>{pretty(name)}</b> — {TX.tr(doc)}")
            label.setWordWrap(True)
            value = QtWidgets.QLabel()
            value.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            back = QtWidgets.QPushButton(TX.trc("the usual color", "Usual"))
            back.setToolTip(TX.tr("Back to the usual color"))
            back.clicked.connect(lambda _=False, name=name: self.run(set_colour, self.shell, name, None))
            for c, w in enumerate((sw, label, value, back)):
                self.grid.addWidget(w, i, c)
            self.lines[name] = (sw, label, value, back)
        lay.addWidget(grid_host)
        self.refresh()

    def run(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001
            self.shell.say(f"colors: {e}")
        self.refresh()

    def refresh(self):
        th = self.shell.theme
        own = own_file(self.shell)
        self.kept.setText(TX.tr("Kept in your theme “{name}”", name=os.path.basename(own)[:-5]) if own
                          else TX.tr("The theme in use is “{name}”; a change makes a theme of your own, “{mine}”", name=th.name, mine=free_name(TX.tr(MINE))))
        self.usual_button.setEnabled(bool(own))
        for name, (sw, _, value, back) in self.lines.items():
            c = th.color(name)
            sw.setStyleSheet(f"QToolButton {{ background: {c.name()}; border: 1px solid {th.color('edge').name()}; border-radius: 3px; }}")
            value.setText(c.name())
            back.setEnabled(c.name().lower() != T.COLORS[name][0].lower())

    def show_matching(self, text):
        words = text.lower().split()
        for name, ws in self.lines.items():
            on = all(w in f"{name} {pretty(name)} {T.COLORS[name][1]} {TX.tr(T.COLORS[name][1])}".lower() for w in words)
            for w in ws:
                w.setVisible(on)

    def pick(self, name):
        """The color picker for `name`, the interface following it as it moves; OK keeps
        it, Cancel puts back what was. Its custom colors are kept for next time."""
        was = self.shell.theme.color(name)
        d = QtWidgets.QColorDialog(was, self)
        d.setOption(QtWidgets.QColorDialog.ColorDialogOption.DontUseNativeDialog)
        d.setWindowTitle(f"{pretty(name)}: {TX.tr(T.COLORS[name][1])}")
        for i, c in enumerate((self.shell.engine.preferences(CUSTOM_COLOURS).get(CUSTOM_COLOURS) or [])[:QtWidgets.QColorDialog.customCount()]):
            QtWidgets.QColorDialog.setCustomColor(i, QtGui.QColor(c))
        d.currentColorChanged.connect(lambda c: self.preview(name, c))
        ok = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
        self.keep_custom()
        self.preview(name, was)
        if ok:
            self.run(set_colour, self.shell, name, d.selectedColor().name())
        else:
            self.refresh()

    def preview(self, name, c):
        """Show `name` as color `c` everywhere, kept nowhere."""
        self.shell.theme.colors[name] = c.name()
        self.shell.theme.apply(QtWidgets.QApplication.instance())
        for h in list(self.shell.widgets.values()):
            h.theme_changed()

    def keep_custom(self):
        custom = [QtWidgets.QColorDialog.customColor(i).name() for i in range(QtWidgets.QColorDialog.customCount())]
        if custom != self.shell.engine.preferences(CUSTOM_COLOURS).get(CUSTOM_COLOURS):
            self.shell.engine.set_preference(CUSTOM_COLOURS, custom)

    def save_as(self, name=None):
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self, TX.tr("Save as a new theme"), TX.tr("Its name:"), text=free_name(TX.tr(MINE)))
            if not ok:
                return
        self.run(save_as, self.shell, name)
