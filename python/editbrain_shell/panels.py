"""Panels: each a kind from the registry (editbrain.registry.panel), built where the
layout puts one, in a host that keeps its place.

Kinds come from files: the shell's own (kinds/), every .py file in
~/.config/editbrain/panels, and those in the folders the "shell.panel_paths"
preference lists. A file saved while the shell runs is loaded again and every panel of
its kinds is rebuilt in place, carrying its state (Panel.state, restore); the engine
is not touched. A panel whose file fails, or that raises in build, on_event, on_theme
or restore, shows the error in its place with a button to try again, and the rest of
the interface carries on.
"""

import json
import os
import re
import time
import traceback

import shiboken6
from PySide6 import QtCore, QtWidgets

from editbrain import runtime
from editbrain import registry
from editbrain import text as TX
from editbrain_shell import layout as L

FLICKS = 705_600_000
MARK_IN, MARK_OUT = "editbrain.mark_in", "editbrain.mark_out"
PANEL_PATHS = "shell.panel_paths"
TEXT_SIZE = "shell.text_size"  # preference: {panel kind: percent of the interface's text}, 100 if not set
TEXT_SIZES = (70, 80, 90, 100, 110, 125, 150, 175, 200)


def text_key(kind):
    """The text size a panel kind takes: a bin's is the bins'."""
    return "bins" if kind == "bin" else kind
BUILT_IN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kinds")
RELOAD_AFTER_MS = 100  # an editor's save is often several writes


def user_dir():
    base = runtime.config_home()
    return os.path.join(base, "editbrain", "panels")


class MonitorState:
    """What a monitor's bar shows, kept from the engine's stream: what it plays, its
    length and rate, where its timecode starts, its playhead and its marks."""

    def __init__(self):
        self.target = 0  # the clip or sequence: what the marks are on
        self.frame = 0
        self.end = 0  # the frame after the last
        self.rate = (24000, 1001)
        self.timecode_start = 0  # flicks
        self.mark_in = self.mark_out = None  # flicks, in the target's time
        self.moving = False  # playing, at any speed or direction
        self.speed = (0, 1)  # its speed as a fraction of 1x, negative backwards; 0 still
        self.sequence = 0  # the sequence it plays, 0 for a clip or none

    def frame_flicks(self):
        return FLICKS * self.rate[1] // self.rate[0]

    def timecode(self, frame):
        """A frame of it as timecode, counted at the rate's whole frames a second
        (non-drop)."""
        fps = round(self.rate[0] / self.rate[1])
        n = self.timecode_start // self.frame_flicks() + frame
        sign = "-" if n < 0 else ""
        n = abs(n)
        return f"{sign}{n // (fps * 3600) % 24:02d}:{n // (fps * 60) % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"

    def duration(self, frames):
        fps = round(self.rate[0] / self.rate[1])
        return f"{frames // (fps * 3600):02d}:{frames // (fps * 60) % 60:02d}:{frames // fps % 60:02d}:{frames % fps:02d}"

    def frame_of(self, text):
        """The frame a typed timecode goes to:
        "01:00:10:00" or its digits "1001000" (paired from the right: frames, seconds,
        minutes, hours; ":" ";" "." "," split them as well); fewer fields keep the
        higher ones of where it is now ("1000" is ten seconds into this minute); a
        leading + or - goes that far from here ("+1:00" a second on, "-12" twelve frames
        back); a trailing "f" counts frames ("+48f", "1200f" from the start). Kept
        within it: the first frame to the last."""
        t = text.strip().replace(" ", "")
        fps = round(self.rate[0] / self.rate[1])
        start = self.timecode_start // self.frame_flicks()
        sign = t[:1] if t[:1] in "+-" and t else ""
        t = t[len(sign):]
        if t.lower().endswith("f"):
            if not t[:-1].isdigit():
                raise ValueError(TX.tr("not a frame count: {text_}", text_=repr(text)))
            n = int(t[:-1])
            frame = self.frame + (n if sign == "+" else -n) if sign else n
        else:
            parts = re.split(r"[:;.,]", t)
            if not t or not all(p.isdigit() or p == "" for p in parts):
                raise ValueError(f"not a timecode: {text!r}")
            if len(parts) == 1:  # digits alone: in pairs from the right
                d = parts[0]
                parts = [d[max(0, i - 2):i] for i in range(len(d), 0, -2)][::-1]
            if len(parts) > 4:
                raise ValueError(f"not a timecode: {text!r}")
            fields = [int(p or 0) for p in parts]
            size = (fps * 3600, fps * 60, fps, 1)[-len(fields):]
            n = sum(f * s for f, s in zip(fields, size))
            if sign:
                frame = self.frame + (n if sign == "+" else -n)
            elif len(fields) == 4:
                frame = n - start
            else:  # the fields typed replace the lowest of where it is now
                now = start + self.frame
                unit = (fps, fps * 60, fps * 3600)[len(fields) - 1]
                frame = now - now % unit + n - start
        return max(0, min(max(self.end - 1, 0), frame))

    def marks(self):
        """(first frame in, frame after the last) of the marks, None for each not set."""
        f = self.frame_flicks()
        return (None if self.mark_in is None else self.mark_in // f,
                None if self.mark_out is None else -(-self.mark_out // f))


class Context:
    """What a panel may use (registry.Panel): the engine, the theme, the monitors' state,
    its own settings kept in the layout, and the status bar."""

    def __init__(self, shell, host):
        self._shell, self._host = shell, host

    @property
    def engine(self):
        return self._shell.engine

    @property
    def theme(self):
        return self._shell.theme

    @property
    def monitors(self):
        return self._shell.monitor_states

    def font(self, name="ui"):
        """A theme font ("ui", "mono") at this panel's text size ("shell.text_size"): what
        a panel draws text with, and what its widgets are given."""
        return self._shell.panel_font(self._host.panel["kind"], name)

    @property
    def panel(self):
        return self._host.panel

    @property
    def args(self):
        return self._host.panel.get("args", {})

    def set_args(self, **args):
        """Change this panel's settings; the layout keeps them."""
        self._host.panel["args"] = {**self.args, **args}
        self._shell.changed()

    def say(self, text):
        self._shell.say(text)

    def key_text(self, action):
        """The key an action is on, as menus show it beside the action ("" for none)."""
        return self._shell.key_text(action)

    def ask(self, text, choices):
        """Ask the user to choose: `choices` is {key: button text}; the key chosen, or
        None for Cancel."""
        return self._shell.ask(text, choices)

    def pick(self, title, text, items, current=0):
        """Ask the user to pick one of `items` (texts) from a list, `current` the one
        offered first; the one picked, or None for Cancel."""
        return self._shell.pick(title, text, items, current)

    def open_panel(self, id, kind, title, **args):
        """Open a panel of `kind` as a tab beside this one (or bring it forward if `id` is
        open already); returns its registry.Panel, or None if it failed to build."""
        return self._shell.open_panel({"id": id, "kind": kind, "title": title, "args": args}, next_to=self._host.panel["id"]).instance

    def button_bar(self, name="bar", default=None):
        """A bar of buttons for this panel (buttons.Bar), its buttons kept in its args under
        `name` ({"across", "down", "size", "labels", "slots"}, `default` until changed). It
        is customized as every bar is, from the Buttons panel."""
        from editbrain_shell import buttons
        default = default or {"across": 6, "down": 1, "slots": []}
        return buttons.Bar(self._shell, lambda: self.args.get(name) or default, lambda c: self.set_args(**{name: c}), default=lambda: default)

    def set_title(self, title):
        """This panel's tab title (kept in the layout)."""
        self._host.panel["title"] = title
        w = self._host.parentWidget()
        # The tab widget, past the stacked widget holding its pages (which has indexOf too).
        while w is not None and not isinstance(w, QtWidgets.QTabWidget):
            w = w.parentWidget()
        if w is not None and w.indexOf(self._host) >= 0:
            w.setTabText(w.indexOf(self._host), L.shown(self._host.panel))
            if hasattr(w, "dress"):
                w.dress(w.indexOf(self._host))
        self._shell.changed()

    def show_in_tab(self, text, colour=None):
        """What this panel shows, after its title on its tab ("Record · Reel 1"), the tab's
        text in theme color `colour` (a name) if given. Only shown, not kept in the
        layout; "" goes back to the title alone."""
        if getattr(self._host, "tab_extra", None) == (text, colour):
            return
        self._host.tab_extra = (text, colour)
        w = self._host.parentWidget()
        while w is not None and not isinstance(w, QtWidgets.QTabWidget):
            w = w.parentWidget()
        if w is not None and w.indexOf(self._host) >= 0 and hasattr(w, "dress"):
            w.dress(w.indexOf(self._host))

    def tip(self, text, widget=None):
        """Say `text` in a tip at the mouse for a moment, and in the status bar."""
        self._shell.show_tip(text, widget)

    def panel_menu(self, at):
        """The panel's own right-click menu at global point `at` (its ⋯'s, else its tab's):
        for a right-click on something of the panel's that has no menu of its own (a
        list's empty space), so no right-click in a panel shows nothing."""
        self._host.own_menu(at)

    def run(self, action, **args):
        """Run a shell action by name, as its key would, with this panel focused; a
        problem is said, not raised."""
        from editbrain_shell import actions as A

        A.run(A.Context(self._shell, self._host.panel), {"action": action, "args": args})


class ErrorView(QtWidgets.QWidget):
    """A panel that failed: what went wrong, and a button to try again."""

    def __init__(self, host, what, text):
        super().__init__()
        self.host = host
        lay = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(f"{host.panel['title']}: {what}")
        title.setStyleSheet(f"color: {host.shell.theme.colors['error']}; font-weight: bold;")
        again = QtWidgets.QPushButton(TX.tr("Reload"))
        again.clicked.connect(host.reload)
        head.addWidget(title, 1)
        head.addWidget(again)
        lay.addLayout(head)
        self.text = QtWidgets.QPlainTextEdit(text)
        self.text.setReadOnly(True)
        self.text.setFont(host.shell.theme.font("mono"))
        lay.addWidget(self.text, 1)
        self.setMinimumSize(120, 60)


class MenuWatch(QtCore.QObject):
    """When a menu last closed, anywhere in the app: Qt sends a right-click's context-menu
    event even after a panel has shown its own menu on the press (the timeline's, a
    monitor's), so the panel's fallback menu must know one was just shown."""

    closed = 0.0

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.Hide and isinstance(obj, QtWidgets.QMenu):
            MenuWatch.closed = time.monotonic()
        return False


_watch = None


def watch_menus():
    """MenuWatch installed, unless the shell's own filter does its job (it sets
    MenuWatch.closed itself: one Python call an event)."""
    global _watch
    app = QtWidgets.QApplication.instance()
    if getattr(app, "editbrain_menu_watch", False):
        return
    if _watch is None and app is not None:
        _watch = MenuWatch(app)
        app.installEventFilter(_watch)


class Host(QtWidgets.QWidget):
    """A panel's place in the layout. Holds the panel's widget, or its error."""

    def contextMenuEvent(self, e):
        """A right-click nothing in the panel answered: the panel's own menu (⋯'s), else
        its tab's (Close, Move to…, Maximize), so every panel has one. Not when the press
        has just shown a menu of its own, or one is showing."""
        if QtWidgets.QApplication.activePopupWidget() is not None or time.monotonic() - MenuWatch.closed < 0.3:
            return
        self.own_menu(e.globalPos())

    def own_menu(self, at):
        """The panel's own menu at global point `at` (⋯'s), else its tab's."""
        self.shell.own_menu = self.panel["id"]  # its menu ends with "This panel" (menus.Menu)
        try:
            if self.instance is not None and hasattr(self.instance, "more_menu") and self.instance.more_menu(at):
                return
        except Exception as ex:  # noqa: BLE001
            self.shell.say(f"{self.panel['title']} panel's menu: {ex}")
        finally:
            self.shell.own_menu = None
        self.shell.panel_menu(self.panel["id"], at)

    def __init__(self, shell, panel):
        super().__init__()
        self.shell, self.panel = shell, panel
        self.instance = None  # the registry.Panel, while it works
        self.error = None  # (what, traceback text) while it does not
        self.header_w = None  # its header()'s widget once asked (False: it has none)
        self.content = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        watch_menus()
        self.build()

    def _show(self, w):
        if self.content is not None:
            self.layout().removeWidget(self.content)
            self.content.setParent(None)
            self.content.deleteLater()
        self.content = w
        self.layout().addWidget(w)

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ParentChange:
            self.keep_header()
        return super().event(e)

    def keep_header(self):
        """Its header taken back from the group it showed in: moved to another group, or
        the groups made again (a layout applied, a project opened), the old group is
        deleted, and the header with it. The new group puts it in its own corner."""
        w = self.header_w
        if w and shiboken6.isValid(w) and w.parent() is not self:
            w.hide()
            w.setParent(self)

    def header(self):
        """The panel's header widget (Panel.header()), made once; None if it has none."""
        if self.header_w and not shiboken6.isValid(self.header_w):
            self.header_w = False  # lost all the same: none rather than a dead one
        if self.header_w is None:
            w = None
            if self.instance is not None:
                try:
                    w = self.instance.header()
                except Exception as ex:  # noqa: BLE001  (a panel's bug: no header, said)
                    self.shell.say(f"{self.panel['title']} panel's header: {ex}")
            self.header_w = w if isinstance(w, QtWidgets.QWidget) else False
        return self.header_w or None

    def build(self, state=None):
        """Make the panel afresh from its kind, given the state to restore."""
        self._close()
        if self.header_w and shiboken6.isValid(self.header_w):
            self.header_w.hide()
            self.header_w.deleteLater()
        self.header_w = None
        kind = registry.panels.get(self.panel["kind"])
        if kind is None:
            failed = self.shell.kind_errors.get(self.panel["kind"])
            if failed:
                return self.fail(TX.tr("its file did not load"), failed)
            return self.fail(TX.tr("no such panel kind"), TX.tr("no panel kind {kind} is registered; the kinds are {kinds}", kind=repr(self.panel['kind']), kinds=', '.join(sorted(registry.panels))))
        t0 = time.perf_counter()
        try:
            inst = kind.cls(Context(self.shell, self))
            w = inst.build()
            if not isinstance(w, QtWidgets.QWidget):
                raise TypeError(f"build() returned {type(w).__name__}, not a widget")
            if state:
                inst.restore(state)
        except Exception:  # noqa: BLE001  (shown in its place)
            return self.fail(TX.tr("it failed to build"), traceback.format_exc())
        self.build_ms = (time.perf_counter() - t0) * 1e3
        self.instance, self.error = inst, None
        w.setFont(self.shell.panel_font(self.panel["kind"]))
        if getattr(inst, "scrolls", False):
            area = QtWidgets.QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            area.setWidget(w)
            w = area
        self._show(w)

    def fail(self, what, text):
        self._close()
        self.error = (what, text)
        self.shell.say(f"{self.panel['title']} panel: {what}")
        try:  # and why, in the log (it was only in the panel's place, lost with the window)
            from . import errors as _errors
            _errors.log(f"{self.panel['title']} panel: {what}\n{text}")
        except Exception:  # noqa: BLE001
            pass
        self._show(ErrorView(self, what, text))

    def _close(self):
        # Hidden first, whatever happens to it next (deleted, made again, replaced): a
        # monitor or scope in it lets the engine go of its window on being hidden, and a
        # native window destroyed under the engine's swapchain costs it its GPU device. A
        # widget deleted, or whose parent is deleted, is told nothing beforehand.
        if self.content is not None and shiboken6.isValid(self.content):
            self.content.hide()
        inst, self.instance = self.instance, None
        if inst is not None:
            try:
                inst.close()
            except Exception:  # noqa: BLE001  (going anyway)
                pass
            # Its timers stopped: one left running would call it after its widgets
            # are gone (made again as a project opens, or closed).
            for t in list(vars(inst).values()):
                if isinstance(t, QtCore.QTimer) and shiboken6.isValid(t):
                    t.stop()

    def call(self, what, method, *args):
        """Run one of the panel's methods; an error takes the panel's place."""
        if self.instance is None:
            return None
        try:
            return getattr(self.instance, method)(*args)
        except Exception:  # noqa: BLE001
            self.fail(TX.tr("it failed in {what}", what=what), traceback.format_exc())
            return None

    def event_(self, event):
        self.call("on_event", "on_event", event)

    def resizing(self, on):
        self.call("on_resizing", "on_resizing", on)

    def theme_changed(self):
        """The theme or the panel's text size changed: its widgets take the font, then
        the panel its on_theme."""
        if self.instance is not None and self.content is not None:
            w = self.content.widget() if isinstance(self.content, QtWidgets.QScrollArea) else self.content
            w.setFont(self.shell.panel_font(self.panel["kind"]))
        self.call("on_theme", "on_theme")
        if self.content is not None:
            self.content.update()

    def state(self):
        """What the panel carries across a rebuild (only what JSON can hold)."""
        s = self.call("state", "state") if self.instance is not None else None
        try:
            json.dumps(s)
        except (TypeError, ValueError):
            return None
        return s

    def reload(self):
        """Its kind's file loaded again, then the panel rebuilt where it was."""
        kind = registry.panels.get(self.panel["kind"])
        path = kind.file if kind else self.shell.kind_files.get(self.panel["kind"])
        if path:
            self.shell.reload_file(path)
        else:
            self.build(self.state())


class Kinds(QtCore.QObject):
    """Loads the panel kinds' files and loads each again when it is saved."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.watch = QtCore.QFileSystemWatcher()
        self.watch.fileChanged.connect(self._changed)
        self.watch.directoryChanged.connect(self._dir_changed)
        self.pending = set()
        self.timer = QtCore.QTimer(singleShot=True, interval=RELOAD_AFTER_MS)
        self.timer.timeout.connect(self._reload_pending)
        self.dirs = []

    def folders(self):
        from editbrain_shell import interface
        if interface.in_default():
            return [BUILT_IN]  # the default interface: the built-in panels only
        extra = []
        try:
            extra = self.shell.engine.preferences(PANEL_PATHS).get(PANEL_PATHS) or []
        except Exception as e:  # noqa: BLE001
            self.shell.say(TX.tr("panel folders: {problem}", problem=e))
        return [BUILT_IN, user_dir()] + [p for p in extra if isinstance(p, str)]

    def load_all(self):
        self.dirs = [d for d in self.folders() if os.path.isdir(d)]
        for d in self.dirs:
            if d not in self.watch.directories():
                self.watch.addPath(d)
            for f in sorted(os.listdir(d)):
                if f.endswith(".py") and not f.startswith("_"):
                    self.load(os.path.join(d, f))

    def load(self, path, reload=False):
        """Load one file; say what it did. Returns the kinds it registers (or did)."""
        path = os.path.abspath(path)
        before = [n for w, n in registry.owned(path) if w == "panel"] or self.shell.file_kinds.get(path, [])
        try:
            registry.load(path, reload=reload)
            ok = True
        except Exception:  # noqa: BLE001  (its panels show it)
            text = traceback.format_exc()
            for k in before:
                self.shell.kind_errors[k] = text
            self.shell.say(TX.tr("{file} did not load", file=os.path.basename(path)))
            ok = False
        kinds = [n for w, n in registry.owned(path) if w == "panel"] if ok else before
        for k in kinds:
            self.shell.kind_files[k] = path
            if ok:
                self.shell.kind_errors.pop(k, None)
        self.shell.file_kinds[path] = kinds
        if path not in self.watch.files() and os.path.exists(path):
            self.watch.addPath(path)
        return kinds

    def _changed(self, path):
        self.pending.add(os.path.abspath(path))
        self.timer.start()

    def _dir_changed(self, d):
        # A new file, or one an editor wrote by replacing it (the watch is lost then).
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            p = os.path.abspath(os.path.join(d, f))
            if f.endswith(".py") and not f.startswith("_") and (p not in self.watch.files() or p not in registry.loaded):
                self.pending.add(p)
        if self.pending:
            self.timer.start()

    def _reload_pending(self):
        paths, self.pending = sorted(self.pending), set()
        for p in paths:
            if os.path.exists(p):
                self.shell.reload_file(p)
