"""The command palette (Ctrl+K): type a few letters of anything the interface can do and
run it. Every action is listed with its key, and each named layout and keymap, and each
plugin's panel, as one of its own; what was run last comes first. F1 shows the chosen one's help."""

import inspect

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import actions as A


def entries(shell):
    """(title, binding, key shown) for everything the palette offers."""
    out = []
    for a in A.ACTIONS.values():
        needs = [p for p in list(inspect.signature(a.fn).parameters.values())[1:] if p.default is inspect.Parameter.empty]
        if not needs:
            out.append((a.title, a.name, shell.key_text(a.name)))
    for n in sorted(shell.named(shell.LAYOUTS)):
        out.append((TX.tr("Layout: {name}", name=n), {"action": "shell.use_layout", "args": {"name": n}}, ""))
    for n in sorted(shell.named(shell.KEYMAPS)):
        out.append((TX.tr("Keymap: {name}", name=n), {"action": "shell.use_keymap", "args": {"name": n}}, ""))
    for kind, title in A.plugin_panels():
        out.append((TX.tr("Panel: {title}", title=title), {"action": "window.plugin_panel", "args": {"kind": kind}}, ""))
    return out


# Words other editors (and people) use, each with the words editbrain's commands use for it.
SYNONYMS = {  # not text
    "cut": ["add edit", "splice", "extract"], "razor": ["add edit"], "blade": ["add edit"], "split": ["add edit"],
    "join": ["through edit"], "insert": ["splice"], "delete": ["lift", "extract", "remove", "trash"], "ripple": ["extract", "trim"],
    "crossfade": ["dissolve", "transition"], "fade": ["dissolve", "dip", "transition"], "cross": ["dissolve"],
    "effect": ["transition", "correction"], "text": ["title"], "caption": ["title"], "lower third": ["title"],
    "export": ["render", "output"], "deliver": ["render", "output"], "volume": ["level", "mixer"], "gain": ["level", "mixer"],
    "audio": ["sound", "mixer"], "grade": ["color", "correction"], "colour": ["color"], "lut": ["look"],
    "shortcut": ["key"], "hotkey": ["key"], "keys": ["keyboard", "keymap"], "preferences": ["setting"], "settings": ["setting"],
    "exit": ["quit"], "close": ["quit", "close"], "import": ["ingest"], "media": ["ingest", "media"], "scrub": ["shuttle", "step"],
    "jog": ["step"], "rewind": ["shuttle back", "go to start"], "play": ["play", "shuttle"], "pause": ["stop"],
    "zoom": ["zoom"], "snap": ["snapping"], "magnet": ["snapping"], "folder": ["bin"], "sequence": ["sequence", "timeline"],
    "track": ["track"], "window": ["panel"], "panel": ["panel"], "workspace": ["layout"], "layout": ["layout"],
    "fullscreen": ["full screen"], "bars": ["bars"], "mini map": ["bin map"], "minimap": ["bin map"], "overview": ["bin map"], "scopes": ["scope", "waveform", "vectorscope"],
}


def _doc(b):
    a = A.ACTIONS.get(b if isinstance(b, str) else b["action"])
    return a.doc.lower() if a else ""


def matches(entries, text, recent=()):
    """The entries every word of `text` is in (its title, action name or help text, or a
    word other editors use for it: "razor" finds Add edit): those matching in their
    title first, starting with the text before the rest, then the recently run, then by
    title."""
    words = text.lower().split()
    def name(b):
        return b if isinstance(b, str) else b["action"]
    def has(w, hay):
        return w in hay or any(x in hay for x in SYNONYMS.get(w, ()))
    def short(e):
        return f"{e[0]} {name(e[1]).replace('_', ' ')}".lower()
    found = [e for e in entries if all(has(w, f"{short(e)} {_doc(e[1])}") for w in words)]
    seen = [repr(r) for r in recent]
    def rank(e):
        r = repr(e[1])
        return (not all(has(w, short(e)) for w in words),
                not e[0].lower().startswith(text.lower().strip()) if words else False,
                seen.index(r) if r in seen else len(seen), e[0].lower())
    return sorted(found, key=rank)


KEY = QtCore.Qt.ItemDataRole.UserRole


class KeyColumn(QtWidgets.QStyledItemDelegate):
    """A row's key drawn at its right, dimmer than its title."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        key = index.data(KEY)
        if key:
            painter.save()
            selected = option.state & QtWidgets.QStyle.StateFlag.State_Selected
            pal = option.palette  # the theme's, through the application palette
            painter.setPen(pal.color(QtGui.QPalette.ColorRole.HighlightedText) if selected else pal.color(QtGui.QPalette.ColorRole.PlaceholderText))
            painter.drawText(option.rect.adjusted(0, 0, -10, 0), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, key)
            painter.restore()


class Palette(QtWidgets.QFrame):
    def __init__(self, shell):
        T = QtCore.Qt.WindowType
        super().__init__(None, T.Popup | T.FramelessWindowHint)
        self.shell, self.panel, self.recent, self.shown = shell, None, [], []
        self.setObjectName("palette")
        t = shell.theme  # the theme's raised surface, sunk field and selection (docs/design-guide.md)
        c = lambda n: t.color(n).name()  # noqa: E731
        self.setStyleSheet(f"""
            QFrame#palette {{ background: {c('raised')}; border: 1px solid {c('line_strong')}; border-radius: 8px; }}
            QLineEdit {{ background: {c('sunken')}; color: {c('text_bright')}; border: 1px solid {c('line')}; border-radius: 5px; padding: 6px; font-size: 14px; }}
            QListWidget {{ background: {c('raised')}; color: {c('text')}; border: none; font-size: 13px; }}
            QListWidget::item {{ padding: 4px 6px; border-radius: 3px; }}
            QListWidget::item:selected {{ background: {c('highlight')}; color: {c('text_bright')}; }}
        """)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.edit = QtWidgets.QLineEdit(placeholderText=TX.tr("Type a command"))
        self.list = QtWidgets.QListWidget()
        self.list.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.list.setItemDelegate(KeyColumn(self.list))
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        self.edit.textChanged.connect(self.fill)
        self.edit.returnPressed.connect(self.run_current)
        self.list.itemClicked.connect(lambda _: self.run_current())
        self.edit.installEventFilter(self)

    def open(self, panel, over):
        """Show it over the top middle of window `over`, for `panel` (the one focused)."""
        self.panel = panel
        self.all = entries(self.shell)
        self.edit.clear()
        self.fill("")
        g = over.geometry() if over else QtGui.QGuiApplication.primaryScreen().geometry()
        w = min(640, g.width() - 40)
        self.setGeometry(g.x() + (g.width() - w) // 2, g.y() + 80, w, 420)
        self.show()
        self.activateWindow()
        self.edit.setFocus()

    def fill(self, text):
        self.shown = matches(self.all, text, self.recent)
        self.list.clear()
        for title, _, key in self.shown:
            item = QtWidgets.QListWidgetItem(title)
            item.setData(KEY, key)
            self.list.addItem(item)
        if self.shown:
            self.list.setCurrentRow(0)

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.KeyPress and e.key() in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
            row = self.list.currentRow() + (1 if e.key() == QtCore.Qt.Key.Key_Down else -1)
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
            return True
        if e.type() == QtCore.QEvent.Type.KeyPress and e.key() == QtCore.Qt.Key.Key_F1 and 0 <= self.list.currentRow() < len(self.shown):
            # The chosen command's help.
            _, binding, _ = self.shown[self.list.currentRow()]
            self.hide()
            name = binding if isinstance(binding, str) else binding["action"]
            A.run(A.Context(self.shell, self.panel), {"action": "help.show", "args": {"page": f"action/{name}"}})
            return True
        return False

    def run_current(self):
        row = self.list.currentRow()
        if not 0 <= row < len(self.shown):
            return
        _, binding, _ = self.shown[row]
        self.hide()
        self.recent = [binding] + [r for r in self.recent if r != binding][:19]
        A.run(A.Context(self.shell, self.panel), binding)
