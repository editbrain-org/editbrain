"""The Keyboard panel: the keymap seen and changed, on a picture of the keyboard (US,
with its number pad) or as a list.

It works through the preferences alone, as any script could: it reads the actions
("shell.actions") and the keymap's changes ("shell.keymap"), and writes the changes
back; the shell takes them at once. The keys in use are the default keys with those
changes made (actions.applied), so a key added to the defaults later reaches everyone
who has not changed it.

The picture shows one section (Anywhere, or a kind of panel's own keys) and one layer
of modifiers at a time: the layer buttons choose it, and holding the modifiers shows
theirs while held. In a panel's section the Anywhere keys show faintly where the
section has none of its own, and a key of its own that covers one is marked in its
corner. Drag a command from the list onto a key to put it there, a key onto another to
move it, and a key off the keyboard to take it off.

The list has every action and its keys in every section: type to find by name, or
press keys (the ⌨ button) to find what is on them. Double-click a row to press the
keys for it.

A key already used in the same section asks before it is replaced. Undo and redo here
go back and forth through the changes made to the keymap, not the project's."""

import json

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell.overflow import FlowLayout

KEYMAP, ACTIONS = "shell.keymap", "shell.actions"
ACTION_MIME = "application/x-editbrain-action"  # an action's name, dragged from the list
KEY_MIME = "application/x-editbrain-key"  # a key on the picture, dragged: its full name
ANYWHERE = "anywhere"
LAYERS = ["", "shift", "ctrl", "alt", "ctrl+shift", "ctrl+alt", "alt+shift", "ctrl+alt+shift"]
TAKES_KEYS = "editbrain_takes_keys"  # a widget with this property true gets every key, the shell's too


def _keys():
    """The US (ANSI) keyboard with its number pad: (name, label, x, y, w, h) in key
    widths. A modifier's name is "@ctrl" (and so on); a key no keymap names is ""."""
    out = []

    def row(y, x, items):
        for it in items:
            if isinstance(it, (int, float)):
                x += it  # a gap
                continue
            name, label, w, *h = it
            out.append((name, label, x, y, w, h[0] if h else 1))
            x += w

    def k(c, label=None, w=1):
        return (c, label or c.upper(), w)

    row(0, 0, [k("escape", "Esc"), 1] + [k(f"f{i}") for i in range(1, 5)] + [0.5] + [k(f"f{i}") for i in range(5, 9)] + [0.5]  # not text
        + [k(f"f{i}") for i in range(9, 13)])
    y = 1.5
    row(y, 0, [k(c) for c in "`1234567890-="] + [k("backspace", "Backspace", 2), 0.25, k("insert", "Ins"), k("home", "Home"),  # not text
                                                 k("pageup", "PgUp"), 0.25, ("", "Num", 1), k("numslash", "/"), k("numstar", "*"), k("numminus", "−")])  # not text
    row(y + 1, 0, [k("tab", "Tab", 1.5)] + [k(c) for c in "qwertyuiop[]"] + [k("\\", "\\", 1.5), 0.25, k("delete", "Del"), k("end", "End"),  # not text
                                                                           k("pagedown", "PgDn"), 0.25, k("num7", "7"), k("num8", "8"), k("num9", "9"),
                                                                           ("numplus", "+", 1, 2)])
    row(y + 2, 0, [("", "Caps", 1.75)] + [k(c) for c in "asdfghjkl;'"] + [k("enter", "Enter", 2.25), 3.5, k("num4", "4"), k("num5", "5"),  # not text
                                                                       k("num6", "6")])
    row(y + 3, 0, [("@shift", "Shift", 2.25)] + [k(c) for c in "zxcvbnm,./"] + [("@shift", "Shift", 2.75), 1.25, k("arrowup", "↑"), 1.25,  # not text
                                                                              k("num1", "1"), k("num2", "2"), k("num3", "3"), ("numenter", "Enter", 1, 2)])  # not text
    row(y + 4, 0, [("@ctrl", "Ctrl", 1.25), ("@meta", "Super", 1.25), ("@alt", "Alt", 1.25), k("space", "Space", 6.25), ("@alt", "Alt", 1.25),  # not text
                   ("@meta", "Super", 1.25), ("", "Menu", 1.25), ("@ctrl", "Ctrl", 1.25), 0.25, k("arrowleft", "←"), k("arrowdown", "↓"),  # not text
                   k("arrowright", "→"), 0.25, ("num0", "0", 2), k("numdot", ".")])
    return out


KEYS = _keys()
WIDE, HIGH = 22.5, 6.5  # the picture's size in key widths

TRANSPORT = {"editbrain.shuttle_back", "editbrain.stop", "editbrain.shuttle_forward", "editbrain.play_stop", "editbrain.step_back",
             "editbrain.step_forward", "editbrain.go_to_start", "editbrain.go_to_end"}
MARKS = {"editbrain.mark_in", "editbrain.mark_out", "editbrain.clear_in", "editbrain.clear_out", "editbrain.clear_marks", "editbrain.go_to_in",
         "editbrain.go_to_out", "editbrain.previous_edit", "editbrain.next_edit"}


def group(name):
    """The color a key with action `name` on it has: by what the action is for."""
    if name in TRANSPORT:
        return "key_transport"
    if name in MARKS:
        return "key_marks"
    if name.startswith(("editbrain.", "transition.")):
        return "key_editing"
    if name.startswith(("bin.", "bins.")):
        return "key_bins"
    if name.startswith("timeline."):
        return "key_timeline"
    if name.startswith(("shell.", "keyboard.")):
        return "key_shell"
    return "key_other"


def full(layer, name):
    """A key's keymap name: "ctrl+shift" and "k" are "ctrl+shift+k"."""
    return A.normal(f"{layer}+{name}" if layer else name) if name != "+" else name


def action_of(b):
    return b if isinstance(b, str) or b is None else b.get("action")


class Picture(QtWidgets.QWidget):
    """The keyboard: each key with what it runs in the section and layer shown."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.chosen = None  # the key name (no modifiers) chosen
        self.hover = None
        self.drop_on = None
        self.pressed = None
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.setMinimumSize(240, 80)  # it scales to its room (unit()); narrower, the keys draw smaller
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)

    def unit(self):
        return min((self.width() - 8) / WIDE, (self.height() - 8) / HIGH)

    def rect_of(self, k):
        u = self.unit()
        x0 = (self.width() - WIDE * u) / 2
        _, _, x, y, w, h = k
        return QtCore.QRectF(x0 + x * u + 1.5, 4 + y * u + 1.5, w * u - 3, h * u - 3)

    def key_at(self, pos):
        for k in KEYS:
            if self.rect_of(k).contains(QtCore.QPointF(pos)):
                return k
        return None

    def paintEvent(self, _):
        o = self.owner
        t = o.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), t.color("base"))
        u = self.unit()
        small, label = QtGui.QFont(t.font("ui")), QtGui.QFont(t.font("ui"))
        small.setPixelSize(max(7, int(u * 0.2)))
        label.setPixelSize(max(7, int(u * 0.17)))
        layer = o.layer()
        held = set(layer.split("+")) if layer else set()
        for k in KEYS:
            name, cap = k[0], k[1]
            r = self.rect_of(k)
            own, under = o.at(name) if name and not name.startswith("@") else (None, None)
            fill = t.color("key")
            if name.startswith("@") and name[1:] in held:
                fill = t.color("highlight")
            elif own:
                fill = t.color(group(own))
            elif under:
                fill = QtGui.QColor(t.color(group(under)))
                fill.setAlpha(70)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, 3, 3)
            if name == self.drop_on or name == self.chosen or name == self.hover:
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.setPen(QtGui.QPen(t.color("focus" if name != self.hover else "text_dim"), 2))
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 3, 3)
            p.setFont(small)
            p.setPen(t.color("text_dim" if not name else "text"))
            p.drawText(r.adjusted(3, 1, -3, -1), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop, cap)
            shown_name = own or under
            if shown_name:
                p.setFont(label)
                c = QtGui.QColor(t.color("text_bright"))
                if not own:
                    c.setAlpha(110)
                p.setPen(c)
                text = o.title(shown_name)
                p.drawText(r.adjusted(3, u * 0.25, -3, -2), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignBottom
                           | QtCore.Qt.TextFlag.TextWordWrap, text)
            if own and under and own != under:  # covers an Anywhere key: marked in its corner
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("text_dim"))
                s = max(4.0, u * 0.14)
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(r.right() - s, r.top()), r.topRight(), QtCore.QPointF(r.right(), r.top() + s)]))
        p.end()

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:
            k = self.key_at(e.pos())
            text = self.owner.describe(k[0]) if k and k[0] and not k[0].startswith("@") else ""
            if text:
                QtWidgets.QToolTip.showText(e.globalPos(), text, self)
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        k = self.key_at(e.position().toPoint())
        self.pressed = None
        if k is None or not k[0]:
            return
        if k[0].startswith("@"):
            self.owner.toggle_modifier(k[0][1:])
            return
        self.chosen = k[0]
        self.pressed = (k[0], e.position().toPoint())
        self.owner.chose(k[0])
        self.update()
        if e.button() == QtCore.Qt.MouseButton.RightButton:
            self.menu(k[0], e.globalPosition().toPoint())

    def menu(self, name, at):
        o = self.owner
        key = full(o.layer(), name)
        own, _ = o.at(name)
        m = M.Menu(o.ctx, "keyboard.key", A.shown(key), help="panel/keyboard", thing={"key": key}, parent=self)
        m.do(TX.tr("Take the key off"), lambda: o.unbind(key), why=None if own else TX.tr("nothing is on it"))
        m.do(TX.tr("Reset the key"), lambda: o.reset(key))
        o.edits_entries(m)
        m.exec(at)

    def mouseMoveEvent(self, e):
        k = self.key_at(e.position().toPoint())
        h = k[0] if k and k[0] and not k[0].startswith("@") else None
        if h != self.hover:
            self.hover = h
            self.update()
        if not (self.pressed and e.buttons() & QtCore.Qt.MouseButton.LeftButton):
            return
        name, at = self.pressed
        if (e.position().toPoint() - at).manhattanLength() < QtWidgets.QApplication.startDragDistance():
            return
        self.pressed = None
        own, _ = self.owner.at(name)
        if not own:
            return
        key = full(self.owner.layer(), name)
        d = QtGui.QDrag(self)
        md = QtCore.QMimeData()
        md.setData(KEY_MIME, key.encode())
        md.setData(ACTION_MIME, own.encode())
        d.setMimeData(md)
        if d.exec(QtCore.Qt.DropAction.MoveAction) == QtCore.Qt.DropAction.IgnoreAction:
            self.owner.unbind(key)  # dragged off the keyboard

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def target(self, e):
        k = self.key_at(e.position().toPoint())
        return k[0] if k and k[0] and not k[0].startswith("@") else None

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(ACTION_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        name = self.target(e)
        if name != self.drop_on:
            self.drop_on = name
            self.update()
        e.acceptProposedAction()  # off a key, the drop is still taken (and does nothing)

    def dragLeaveEvent(self, _):
        self.drop_on = None
        self.update()

    def dropEvent(self, e):
        name = self.target(e)
        self.drop_on = None
        md = e.mimeData()
        e.acceptProposedAction()
        self.update()
        if name is None:
            return
        key = full(self.owner.layer(), name)
        if md.hasFormat(KEY_MIME):
            fro = bytes(md.data(KEY_MIME)).decode()
            if fro != key:
                QtCore.QTimer.singleShot(0, lambda: self.owner.move(fro, key))  # after the drag ends: it may ask
        else:
            act = bytes(md.data(ACTION_MIME)).decode()
            if self.owner.would_ask(key, act):
                QtCore.QTimer.singleShot(0, lambda: self.owner.bind(key, act))  # after the drag ends: it asks
            else:
                self.owner.bind(key, act)  # at once: waiting would put it behind the repaint
        self.chosen = name
        self.owner.chose(name)


class Commands(QtWidgets.QListWidget):
    """Every action, to drag onto a key."""

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly)

    def mimeData(self, items):
        md = QtCore.QMimeData()
        if items:
            md.setData(ACTION_MIME, items[0].data(QtCore.Qt.ItemDataRole.UserRole).encode())
        return md

    def mimeTypes(self):
        return [ACTION_MIME]


class Catcher(QtWidgets.QLineEdit):
    """Takes the next key pressed (every key: the shell's keys don't run while it has
    focus) and hands its name on; Escape gives up."""

    def __init__(self):
        super().__init__()
        self.setProperty(TAKES_KEYS, True)
        self.setReadOnly(True)
        self.then = None
        self.hide()

    def catch(self, prompt, then):
        self.then = then
        self.setText(prompt)
        self.show()
        self.setFocus()

    def keyPressEvent(self, e):
        name = A.key_name(e)
        if name is None:
            return  # a modifier alone: wait for the key
        then, self.then = self.then, None
        self.hide()
        if name != "escape" and then is not None:
            then(name)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.then = None
        QtCore.QTimer.singleShot(0, self.hide)


@registry.panel("keyboard", "Keyboard")
class Keyboard(registry.Panel):
    """The keymap, on a picture of the keyboard or as a list, changed by dragging
    commands onto keys or pressing keys for them."""

    keys = {"ctrl+z": "keyboard.undo", "ctrl+r": "keyboard.redo", "ctrl+shift+z": "keyboard.redo",
            "delete": "keyboard.take_off", "backspace": "keyboard.take_off"}

    def build(self):
        self.changes = {}
        self.past, self.future = [], []
        self.held = None  # the layer held down on the real keyboard, while held
        self.chosen = self.ctx.args.get("layer", "")
        self.section = self.ctx.args.get("section", ANYWHERE)
        self.titles = {}
        self.read_actions()
        self.read_keymap()

        root = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(root)
        v.setContentsMargins(4, 4, 4, 4)
        bar = FlowLayout()  # wraps when the panel is narrow
        # Keyboard / List in the header (docs/design-guide.md).
        self.views = CT.Segmented(self.ctx, [("keyboard", TX.tr("Keyboard")), ("list", TX.tr("List"))], "keyboard", on_change=self.show_view)
        bar.addWidget(QtWidgets.QLabel(TX.tr("Keys for")))
        self.sections = QtWidgets.QComboBox()
        self.sections.currentIndexChanged.connect(lambda _: self.set_section(self.sections.currentData()))
        bar.addWidget(self.sections)
        self.layers = QtWidgets.QButtonGroup(root)
        self.layer_buttons = QtWidgets.QWidget()
        lb = FlowLayout(self.layer_buttons)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.setSpacing(2)
        for i, layer in enumerate(LAYERS):
            b = QtWidgets.QToolButton(text="+".join(m.capitalize() for m in layer.split("+")) if layer else TX.tr("None"), checkable=True)
            self.layers.addButton(b, i)
            lb.addWidget(b)
        self.layers.idClicked.connect(lambda i: self.set_layer(LAYERS[i]))
        bar.addWidget(self.layer_buttons)
        bar.addStretch(1)
        for text, act in ((TX.tr("Undo"), "keyboard.undo"), (TX.tr("Redo"), "keyboard.redo"), (TX.tr("Reset key"), "keyboard.reset_key"),
                          (TX.tr("Reset all"), "keyboard.reset_all")):
            b = H.tag(QtWidgets.QToolButton(text=text), act)
            b.clicked.connect(lambda _=False, act=act: self.ctx.run(act))
            bar.addWidget(b)
        self.named = QtWidgets.QToolButton(text=TX.tr("Keymaps"), popupMode=QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(self.named)
        menu.aboutToShow.connect(lambda: self.fill_named(menu))
        self.named.setMenu(menu)
        bar.addWidget(self.named)
        v.addLayout(bar)
        self.catcher = Catcher()
        v.addWidget(self.catcher)

        self.stack = QtWidgets.QStackedWidget()
        # The keyboard view: commands to drag, and the picture.
        kb = QtWidgets.QSplitter()
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.find = QtWidgets.QLineEdit(placeholderText=TX.tr("Find a command"))
        self.find.textChanged.connect(lambda _: self.fill_commands())
        lv.addWidget(self.find)
        self.commands = Commands()
        self.commands.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.commands.customContextMenuRequested.connect(self.command_menu)
        lv.addWidget(self.commands)
        kb.addWidget(left)
        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.picture = Picture(self)
        rv.addWidget(self.picture, 1)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        rv.addWidget(self.info)
        kb.addWidget(right)
        kb.setStretchFactor(1, 1)
        kb.setSizes([220, 900])
        self.stack.addWidget(kb)
        # The list view.
        lw = QtWidgets.QWidget()
        lwv = QtWidgets.QVBoxLayout(lw)
        lwv.setContentsMargins(0, 0, 0, 0)
        fl = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit(placeholderText=TX.tr("Find by name or key"))
        self.search.textChanged.connect(lambda _: self.fill_list())
        fl.addWidget(self.search)
        self.by_key = QtWidgets.QToolButton(text="⌨", toolTip=TX.tr("Press keys to find what is on them"))
        self.by_key.clicked.connect(lambda: self.catcher.catch(TX.tr("Press the keys to find…"), self.find_key))
        fl.addWidget(self.by_key)
        lwv.addLayout(fl)
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([TX.tr("Command"), TX.tr("Keys for"), TX.tr("Key")])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(lambda r, _: self.press_for(r))
        self.table.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.row_menu)
        lwv.addWidget(self.table)
        self.stack.addWidget(lw)
        v.addWidget(self.stack, 1)

        self.watch_modifiers = Modifiers(self)
        QtWidgets.QApplication.instance().installEventFilter(self.watch_modifiers)
        self.root = root
        self.fill_sections()
        self.show_layer()
        self.fill_commands()
        self.show_view(self.ctx.args.get("view", "keyboard"))
        return root

    def close(self):
        QtWidgets.QApplication.instance().removeEventFilter(self.watch_modifiers)

    def state(self):
        return {"past": self.past, "future": self.future}

    def restore(self, s):
        self.past, self.future = s.get("past", []), s.get("future", [])

    # What is known.

    def read_actions(self):
        acts = self.ctx.engine.preferences(ACTIONS).get(ACTIONS) or []
        self.titles = {a["name"]: a["title"].rstrip("…") for a in acts}
        self.docs = {a["name"]: a.get("doc", "") for a in acts}

    def read_keymap(self):
        km = self.ctx.engine.preferences(KEYMAP).get(KEYMAP)
        self.changes = A.changes_of(km) if km is not None and not A.check(km) else {}
        self.defaults = A.defaults()
        self.in_use = A.applied(self.changes, self.defaults)

    def on_event(self, event):
        if not event.HasField("preference"):
            return
        if event.preference.key == KEYMAP:
            self.read_keymap()
            self.refresh()
        elif event.preference.key == ACTIONS:
            self.read_actions()
            self.fill_sections()
            self.fill_commands()
            self.refresh()

    def on_theme(self):
        self.fill_commands()
        self.picture.update()

    def title(self, name):
        return self.titles.get(name, name)

    def section_title(self, section):
        if section == ANYWHERE:
            return TX.tr("Anywhere")
        k = registry.panels.get(section)
        return k.title if k is not None else section

    def layer(self):
        return self.held if self.held is not None else self.chosen

    def at(self, name):
        """What key `name` runs in the layer shown: (the section's own action, or None;
        the Anywhere action, or None, when the section is a panel's)."""
        key = full(self.layer(), name)
        own = action_of((self.in_use.get(self.section) or {}).get(key))
        under = action_of(self.in_use.get(ANYWHERE, {}).get(key)) if self.section != ANYWHERE else None
        return own, under

    def describe(self, name, key=None):
        key = key or full(self.layer(), name)
        own = action_of((self.in_use.get(self.section) or {}).get(key))
        under = action_of(self.in_use.get(ANYWHERE, {}).get(key)) if self.section != ANYWHERE else None
        where = self.section_title(self.section)
        lines = [f"{A.shown(key)} · {where}: {self.title(own) if own else TX.tr('nothing')}"]
        if own and own in self.docs and self.docs[own]:
            lines.append(self.docs[own].split("\n")[0])
        if under and own and under != own:
            lines.append(TX.tr("It covers {command} (Anywhere) while a {panel} panel is focused.", command=self.title(under), panel=where))
        elif under and not own:
            lines.append(TX.tr("Anywhere: {command}", command=self.title(under)))
        if (self.changes.get(self.section) or {}).get(key, ...) is not ...:
            lines.append(TX.tr("Changed from the default."))
        return "\n".join(lines)

    # Showing.

    def header(self):
        return self.views

    def show_view(self, view):
        self.stack.setCurrentIndex(1 if view == "list" else 0)
        self.views.set_value(view)
        self.layer_buttons.setVisible(view != "list")
        if self.ctx.args.get("view", "keyboard") != view:
            self.ctx.set_args(view=view)
        if view == "list":
            self.fill_list()

    def fill_sections(self):
        kinds = sorted((k for k in registry.panels if A.defaults().get(k) or k in self.changes or k in ("timeline", "monitor", "bin")),
                       key=lambda k: self.section_title(k))
        self.sections.blockSignals(True)
        self.sections.clear()
        for s in [ANYWHERE] + kinds:
            self.sections.addItem(self.section_title(s), s)
        i = self.sections.findData(self.section)
        self.sections.setCurrentIndex(i if i >= 0 else 0)
        self.section = self.sections.currentData()
        self.sections.blockSignals(False)

    def set_section(self, section):
        self.section = section or ANYWHERE
        i = self.sections.findData(self.section)
        if i >= 0 and i != self.sections.currentIndex():
            self.sections.blockSignals(True)
            self.sections.setCurrentIndex(i)
            self.sections.blockSignals(False)
        if self.ctx.args.get("section") != self.section:
            self.ctx.set_args(section=self.section)
        self.refresh()

    def set_layer(self, layer):
        self.chosen = layer
        if self.ctx.args.get("layer", "") != layer:
            self.ctx.set_args(layer=layer)
        self.show_layer()

    def toggle_modifier(self, m):
        mods = set(self.chosen.split("+")) - {""}
        mods ^= {m}
        layer = "+".join(x for x in A.MODIFIERS if x in mods)
        if layer not in LAYERS:
            self.ctx.say(TX.tr("{keys} has no layer here", keys=A.shown(layer + "+x")[:-1 if A.MAC else -2]))
            return
        self.set_layer(layer)

    def hold(self, mods):
        """Modifiers held on the keyboard show their layer while held."""
        layer = "+".join(m for m in A.MODIFIERS if m in mods and m != "meta")
        held = layer if layer else None
        if held != self.held:
            self.held = held
            self.show_layer()

    def show_layer(self):
        b = self.layers.button(LAYERS.index(self.layer())) if self.layer() in LAYERS else None
        if b is not None:
            b.setChecked(True)
        self.picture.update()
        self.chose(self.picture.chosen)

    def refresh(self):
        self.picture.update()
        self.chose(self.picture.chosen)
        if self.stack.currentIndex() == 1:
            self.fill_list()

    def chose(self, name):
        self.info.setText(self.describe(name) if name else TX.tr("Drag a command onto a key; drag a key off the keyboard to take it off."))

    def fill_commands(self):
        t = self.ctx.theme
        want = self.find.text().lower()
        self.commands.clear()
        for name, title in sorted(self.titles.items(), key=lambda nt: nt[1].lower()):
            if want and want not in title.lower() and want not in name.lower():
                continue
            it = QtWidgets.QListWidgetItem(title)
            it.setData(QtCore.Qt.ItemDataRole.UserRole, name)
            pm = QtGui.QPixmap(10, 10)
            pm.fill(t.color(group(name)))
            it.setIcon(QtGui.QIcon(pm))
            keys = [A.shown(k) for s, k in self.bound_to(name) if s in (self.section, ANYWHERE)]
            it.setToolTip(f"{name}\n{', '.join(keys) if keys else 'no key'}")
            self.commands.addItem(it)

    def bound_to(self, name):
        return [(s, k) for s, keys in self.in_use.items() for k, b in keys.items() if action_of(b) == name]

    def rows(self):
        """The list's rows: (action, section, key) for each key, and (action, None, None)
        for an action with none."""
        out = []
        for name in self.titles:
            found = sorted(self.bound_to(name), key=lambda sk: (sk[0] != ANYWHERE, sk[0], len(sk[1]), sk[1]))
            out += [(name, s, k) for s, k in found] or [(name, None, None)]
        return sorted(out, key=lambda r: (self.title(r[0]).lower(), r[1] != ANYWHERE, r[1] or "", r[2] or ""))

    def fill_list(self):
        want = self.search.text().strip().lower()
        key = self.search.property("key")
        rows = []
        for r in self.rows():
            if key:
                if r[2] != key:
                    continue
            elif want and not any(want in x.lower() for x in (self.title(r[0]), r[0], A.shown(r[2]) if r[2] else "")):
                continue
            rows.append(r)
        self.list_rows = rows
        self.table.setRowCount(len(rows))
        for i, (name, s, k) in enumerate(rows):
            cells = [self.title(name), self.section_title(s) if s else "", A.shown(k) if k else ""]
            for j, text in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(text)
                if j == 0:
                    it.setToolTip(f"{name}\n{self.docs.get(name, '')}".strip())
                if j == 2 and s and k and (self.changes.get(s) or {}).get(k, ...) is not ...:
                    it.setToolTip(TX.tr("Changed from the default"))
                self.table.setItem(i, j, it)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(1)

    def key_for(self, name):
        """Show `name` in the list and wait for a key for it (Change its key… from a button)."""
        self.show_view("list")
        self.search.setProperty("key", None)
        self.search.setText(name)
        self.fill_list()
        row = next((i for i, r in enumerate(self.list_rows) if r[0] == name), None)
        if row is not None:
            self.table.selectRow(row)
            self.press_for(row)

    def find_key(self, key):
        self.search.blockSignals(True)
        self.search.setText(A.shown(key))
        self.search.blockSignals(False)
        self.search.setProperty("key", key)
        self.fill_list()
        self.search.textEdited.connect(self._forget_key)

    def _forget_key(self, _):
        self.search.setProperty("key", None)
        try:
            self.search.textEdited.disconnect(self._forget_key)
        except (RuntimeError, TypeError):
            pass
        self.fill_list()

    def press_for(self, row):
        """Press the keys for a row's action: a row with a key has it replaced, one with
        none gets a key in the section shown."""
        name, s, k = self.list_rows[row]
        section = s or self.section
        self.catcher.catch(TX.tr("Press the keys for {command} ({where})… Escape gives up", command=self.title(name), where=self.section_title(section)),
                           lambda key: self.bind(key, name, section=section, instead=k))

    def row_menu(self, at):
        row = self.table.rowAt(at.y())
        if row < 0:
            return self.ctx.panel_menu(self.table.viewport().mapToGlobal(at))
        name, s, k = self.list_rows[row]
        m = M.Menu(self.ctx, "keyboard.row", self.title(name), help=f"action/{name}", thing={"action": name}, parent=self.table)
        m.do(TX.tr("Press a new key…") if k else TX.tr("Press a key…"), lambda: self.press_for(row))
        if k:
            m.do(TX.tr("Add another key…"), lambda: self.catcher.catch(
                TX.tr("Press another key for {command} ({where})…", command=self.title(name), where=self.section_title(s)), lambda key: self.bind(key, name, section=s)))
            m.do(TX.tr("Take the key off"), lambda: self.unbind(k, section=s))
            m.do(TX.tr("Reset the key"), lambda: self.reset(k, section=s))
        self.edits_entries(m)
        m.exec(self.table.viewport().mapToGlobal(at))

    def command_menu(self, at):
        """A command's right-click in the list to drag from: a key for it, its help."""
        it = self.commands.itemAt(at)
        if it is None:
            return self.ctx.panel_menu(self.commands.viewport().mapToGlobal(at))
        name = it.data(QtCore.Qt.ItemDataRole.UserRole)
        section = self.section
        m = M.Menu(self.ctx, "keyboard.command", self.title(name), help=f"action/{name}", thing={"action": name}, parent=self.commands)
        m.do(TX.tr("Press a key for it…"), lambda: self.catcher.catch(TX.tr("Press the keys for {command} ({where})… Escape gives up", command=self.title(name), where=self.section_title(section)),
                                                               lambda key: self.bind(key, name, section=section)))
        self.edits_entries(m)
        m.exec(self.commands.viewport().mapToGlobal(at))

    def edits_entries(self, m):
        m.sep()
        m.command("keyboard.undo")
        m.command("keyboard.redo")
        m.command("keyboard.reset_all")

    def fill_named(self, menu):
        menu.clear()
        menu.addAction(TX.tr("Save keymap as…"), lambda: self.ctx.run("shell.save_keymap_as"))
        named = self.ctx.engine.preferences(A_KEYMAPS).get(A_KEYMAPS) or {}
        if named:
            menu.addSeparator()
        for n in sorted(named):
            menu.addAction(n, lambda n=n: self.ctx.run("shell.use_keymap", name=n))
        menu.addSeparator()
        menu.addAction(TX.tr("Default keymap"), lambda: self.ctx.run("shell.default_keymap"))

    # Changing: each change is one step back and forth here, written to the engine.

    def write(self, changes):
        """Keep `changes`, kept small: a key set as the default has it is no change."""
        tidy = {}
        for section, keys in changes.items():
            for k, b in keys.items():
                d = (self.defaults.get(section) or {}).get(k)
                # A panel's key put back as its default, where the same key is put Anywhere:
                # kept, as that is what says the panel keeps it (actions.applied).
                kept_back = section != ANYWHERE and b is not None and (changes.get(ANYWHERE) or {}).get(k)
                if (b == d and not kept_back) or (b is None and d is None):
                    continue
                tidy.setdefault(section, {})[k] = b
        if tidy == self.changes:
            return
        self.past.append(self.changes)
        self.future = []
        self.put(tidy)

    def put(self, changes):
        self.changes = changes
        self.in_use = A.applied(changes, self.defaults)
        # Through the shell: its keys change at once, not when the engine's echo comes
        # back (behind any painting); the shell keeps it in the engine.
        self.ctx.run("shell.set_keymap", changes=changes)
        self.refresh()

    def copy(self):
        return json.loads(json.dumps(self.changes))

    def would_ask(self, key, name, section=None):
        """Whether putting `name` on `key` asks first: another action is there."""
        there = action_of((self.in_use.get(section or self.section) or {}).get(A.normal(key)))
        return bool(there) and there != name

    def bind(self, key, name, section=None, instead=None):
        """Put action `name` on `key` in `section` (the one shown); one there already is
        asked about first. `instead`: a key of the action's to take off at the same time."""
        section = section or self.section
        key = A.normal(key)
        there = action_of((self.in_use.get(section) or {}).get(key))
        if there == name and instead in (None, key):
            return
        if there and there != name:
            if self.ctx.ask(f"{A.shown(key)} is {self.title(there)} ({self.section_title(section)}). Put {self.title(name)} there instead?",
                            {"replace": "Replace"}) != "replace":
                return
        c = self.copy()
        if instead and instead != key:
            c.setdefault(section, {})[instead] = None
        c.setdefault(section, {})[key] = name
        self.write(c)
        under = action_of(self.in_use.get(ANYWHERE, {}).get(key)) if section != ANYWHERE else None
        v = {"key": A.shown(key), "command": self.title(name), "where": self.section_title(section)}
        said = TX.tr("{key} is {command} ({where}); it covers {under} (Anywhere) while a {where} panel is focused", under=self.title(under), **v) if under and under != name else TX.tr("{key} is {command} ({where})", **v)
        if section == ANYWHERE:
            # A panel's default on the same key gives way (actions.applied): said, so its command is not lost unseen.
            lost = next((l for k, l in A.given_way(self.changes, self.defaults) if k == key), [])
            if lost:
                said = TX.tr("{key} is {command} ({where}); it takes the key from {others}", others=", ".join(f"{self.title(action_of(b))} ({self.section_title(s)})" for s, b in lost), **v)
        self.ctx.say(said)

    def unbind(self, key, section=None):
        section = section or self.section
        if not (self.in_use.get(section) or {}).get(key):
            return
        c = self.copy()
        c.setdefault(section, {})[key] = None
        self.write(c)

    def move(self, fro, to, section=None):
        section = section or self.section
        name = action_of((self.in_use.get(section) or {}).get(fro))
        if name:
            self.bind(to, name, section=section, instead=fro)

    def reset(self, key, section=None):
        section = section or self.section
        c = self.copy()
        (c.get(section) or {}).pop(key, None)
        self.write(c)

    # Its actions.

    @registry.panel_action("keyboard.undo", "Undo a keymap change")
    def undo(self):
        """Undo the last keymap change made in this panel (the project's own undo is Ctrl+Z
        elsewhere)."""
        if self.past:
            self.future.append(self.changes)
            self.put(self.past.pop())

    @registry.panel_action("keyboard.redo", "Redo a keymap change")
    def redo(self):
        """Redo the keymap change last undone."""
        if self.future:
            self.past.append(self.changes)
            self.put(self.future.pop())

    @registry.panel_action("keyboard.take_off", "Take the chosen key off")
    def take_off(self):
        """Take the command off the chosen key (on the keyboard picture, or the chosen row
        of the list), so the key does nothing there."""
        if self.picture.chosen and self.stack.currentIndex() == 0:
            self.unbind(full(self.layer(), self.picture.chosen))
        elif self.stack.currentIndex() == 1 and self.table.currentRow() >= 0:
            _, s, k = self.list_rows[self.table.currentRow()]
            if k:
                self.unbind(k, section=s)

    @registry.panel_action("keyboard.reset_key", "Reset the chosen key")
    def reset_key(self):
        """Put the chosen key back as the default keymap has it."""
        if self.stack.currentIndex() == 1 and self.table.currentRow() >= 0:
            _, s, k = self.list_rows[self.table.currentRow()]
            if k:
                self.reset(k, section=s)
        elif self.picture.chosen:
            self.reset(full(self.layer(), self.picture.chosen))

    @registry.panel_action("keyboard.reset_all", "Reset every key to the default")
    def reset_all(self):
        """Put every key back as the default keymap has it, after asking."""
        if self.changes and self.ctx.ask("Put every key back as the default has it?", {"reset": "Reset all"}) == "reset":
            self.write({})

    @registry.panel_action("keyboard.show_keyboard", "Show the keyboard")
    def show_keyboard(self):
        """Show the keys on a picture of the keyboard, a layer for each set of modifiers
        held."""
        self.show_view("keyboard")

    @registry.panel_action("keyboard.show_list", "Show the keys as a list")
    def show_list(self):
        """Show every command as a list with its keys in every section, to find a command by
        name or by key."""
        self.show_view("list")


A_KEYMAPS = "shell.keymaps"


class Modifiers(QtCore.QObject):
    """Modifiers held while the Keyboard panel has focus show their layer."""

    KEYS = {QtCore.Qt.Key.Key_Control: "ctrl", QtCore.Qt.Key.Key_Shift: "shift", QtCore.Qt.Key.Key_Alt: "alt", QtCore.Qt.Key.Key_Meta: "meta"}

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease) and e.key() in self.KEYS:
            root = getattr(self.owner, "root", None)
            f = QtWidgets.QApplication.focusWidget()
            inside = [w for w in (f, obj if isinstance(obj, QtWidgets.QWidget) else None) if w is not None and (w is root or (root is not None and root.isAncestorOf(w)))]
            if inside and not self.owner.catcher.isVisible():
                M = QtCore.Qt.KeyboardModifier
                m = e.modifiers()
                held = {n for n, flag in zip(A.MODIFIERS, (M.ControlModifier, M.AltModifier, M.ShiftModifier, M.MetaModifier)) if m & flag}
                # The key's own modifier: Qt may count it in or not as it goes down and up.
                held = held | {self.KEYS[e.key()]} if t == QtCore.QEvent.Type.KeyPress else held - {self.KEYS[e.key()]}
                self.owner.hold(held)
        elif t == QtCore.QEvent.Type.ApplicationStateChange or (t == QtCore.QEvent.Type.FocusOut and obj is QtWidgets.QApplication.focusWidget()):
            if self.owner.held is not None:
                self.owner.hold(set())
        return False
