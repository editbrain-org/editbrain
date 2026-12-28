"""Right-click menus, built the same way everywhere:

- every entry is a command: its title, its key from the live keymap, and F1 on a lit
  entry opens that command's help;
- it acts on what was clicked: the panel clicked takes the focus first, so the menu and
  the keys mean the same thing;
- a command that can't be done now is grayed, the reason on hover; one that never
  applies to the thing is left out;
- the same order: a heading naming the thing, what is done most, edits, submenus by
  subject, the panel's own, then "Help on …" last;
- panels and scripts add their own commands to a menu by its place name
  (registry.menu_entry("timeline.clip", "my.action")), shown before the Help line.

    m = menus.Menu(ctx, "timeline.clip", "Clip · Interview_03", help="panel/timeline")
    m.command("editbrain.match_frame")
    m.command("timeline.off_on", "Turn on" if off else "Turn off")
    m.command("editbrain.join_edit", why=None if through else "not on a through edit")
    t = m.sub("Transition")
    t.command("transition.quick")
    m.exec(e.globalPos())

The places a script can add to are PLACES.
"""

import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import actions as A

PAGE = "editbrain_help_page"  # a menu's property: the help page F1 gives off a command
QMENU = QtWidgets.QMenu  # as loaded (a check may stand another in for menus it opens)

PLACES = {  # not text: what each place is, for a script and its checks
    "timeline.clip": "a clip (or the clips chosen) in the timeline",
    "timeline.lane": "empty space on a track in the timeline",
    "timeline.empty": "the timeline under its tracks, or with no sequence loaded",
    "transcript.words": "words chosen in the Transcript panel",
    "editlist.rows": "rows chosen in the Edit list panel",
    "editlist.words": "words chosen of an Edit list row",
    "timeline.ruler": "the timeline's time ruler",
    "timeline.transition": "a transition's band in the timeline",
    "timeline.header": "a track's header in the timeline",
    "timeline.columns": "the strip above the timeline's track headers (the columns' all on and off)",
    "timeline.marker": "a marker, or the Boss or Worker, in the timeline",
    "timeline.source": "the source sequence shown in the timeline's Source tab",
    "monitor.picture": "a monitor's picture (record or source)",
    "monitor.angles": "the source monitor's Picture and Sound lists, with a multicam loaded",
    "monitor.bar": "a monitor's position bar",
    "monitor.marker": "a marker on a monitor's position bar",
    "bins.tree": "a bin or folder in the Bins panel",
    "bin.row": "a clip or sequence in a bin",
    "bin.empty": "empty space in a bin",
    "projects.window": "the Projects and libraries window: a project's or library's right-click and its ⋯",
    "project_media": "the Project media tab: its files' right-click and its ⋯",
    "bin.incoming": "a file coming into a bin, in the rows at its foot",
    "mixer.strip": "a strip in the Audio Mixer",
    "inserts": "an audio insert, or a chain's Add insert (the Mixer's strips, the Inspector, an insert's panel)",
    "captions": "a caption cue in the Captions panel, or its track, standard and style choosers",
    "output.job": "a render in the Output queue",
    "output.preset": "a render preset in the Output panel",
    "markers.row": "a marker in the Markers panel",
    "history.row": "a step in the Undo history panel",
    "performances.panel": "the Performances panel (its ⋯ and right-click)",
    "tracking.panel": "the Tracking panel (its ⋯ and right-click)",
    "tracking.point": "a point or plane in the Tracking panel's list",
    "particles.panel": "the Particles panel (its ⋯ and right-click)",
    "particles.look": "the Particles panel's Look",
    "particles.lane": "a performed control's lane in the Particles panel",
    "keyboard.command": "a command in the keymap editor's list to drag from",
    "keyboard.row": "a row of the keymap editor's list of keys",
    "keyboard.key": "a key on the keymap editor's keyboard",
    "colour": "the Color tab",
    "title": "the Title tab",
    "help": "the Help panel",
    "settings": "the Settings panel (its ⋯)",
    "page.setup": "a setup's heading or its one column in the Page's grid",
    "page.hidden": "the list of hidden setups under the Page's hidden button",
    "people.person": "a person in the People panel",
    "buttons.button": "a button in the Buttons panel",
    "toolbar.slot": "a toolbar or button bar",
    "tool_strip": "the tool strip down the window's left",
    "panel.tab": "a panel's tab",
    "page.tab": "a page's tab",
    "screening": "full-screen playback",
    # Added with the redesign (docs/design-guide.md): menus that were raw, and places in use.
    "inspector": "the Inspector",
    "timeline.keys": "keyframes in the timeline's drawer",
    "scopes": "a scope's cell",
    "page.take": "a take's column or lane on the Page",
    "page.sheet": "a page of the script on the Page, and the Page's ⋯",
    "titler.key": "a key on the Titler's frame strip",
    "titler.layer": "a layer in the Titler's list",
    "mixer.automation": "a strip's automation mode in the Audio Mixer",
    "bin.columns": "a bin's column headings (list view)",
    "projects.folders": "the Projects and libraries window's Folders",
    "panel.more": "a panel header's ⋯ (the panel's own menu)",
    "assistant": "the Assistant panel",
    "keyer": "the Keyer panel",
    "timeline.paint": "a paint drawer in the timeline",
    "timeline.scenes": "the timeline's scene grouping",
    "timeline.point": "edit points chosen in the timeline",
    "found.take": "a take in the Found panel",
    "find.row": "a result in the Find panel",
    "find": "the Find panel",
    "characters.panel": "the Characters panel (its ⋯ and right-click)",
    "inspector.mask": "a mask's row in the Inspector",
    "ofx": "an OpenFX effect in the Inspector",
    "compare": "the Compare panel's Tracks button",
}


def shell_of(ctx):
    return getattr(ctx, "_shell", None) or ctx.shell


def help_title(page):
    """What "Help on …" names for a help page."""
    if page.startswith("panel/"):
        k = registry.panels.get(page[6:])
        return TX.tr("Help on the {panel} panel", panel=k.shown) if k else TX.tr("Help")
    if page.startswith("action/"):
        a = A.ACTIONS.get(page[7:])
        return TX.tr("Help on {command}", command=a.title[0].lower() + a.title[1:]) if a else TX.tr("Help")
    if page.startswith("task/"):
        from . import help as H
        path = os.path.join(H.HELP, "tasks", page[5:] + ".md")
        return TX.tr("Help on {page}", page=H.read(path)[0]) if os.path.exists(path) else TX.tr("Help")
    return TX.tr("Help")


def fit_on_screen(at, size):
    """Where a menu `size` big goes for global point `at`: there, else opening leftwards
    and upwards from it, kept on the screen `at` is on. Done here, not left to Qt: on the
    user's Hyprland at 150% Qt moved a menu that would run off a screen's right edge to
    x = -300, off every screen (the right-hand panels' menus never showed).
    No point given (a menu opened from a key, or a check): at the pointer."""
    if at is None:
        at = QtGui.QCursor.pos()
    scr = QtGui.QGuiApplication.screenAt(at)
    if scr is None:
        return at
    g = scr.availableGeometry()
    x, y = at.x(), at.y()
    if x + size.width() > g.right() + 1:
        x = max(g.left(), x - size.width())
    if y + size.height() > g.bottom() + 1:
        y = max(g.top(), y - size.height())
    return QtCore.QPoint(x, y)


class Menu:
    """A right-click menu (or one of its submenus) by the rules above. `ctx` is a panel's
    context (the panel clicked) or an actions.Context; `place` its place name, for the
    entries panels and scripts add; `thing` what was clicked, given to their `when`."""

    def __init__(self, ctx, place=None, heading=None, help=None, thing=None, parent=None, qmenu=None, own=False):
        self.ctx, self.place, self.thing = ctx, place, thing
        self.shell = shell_of(ctx)
        self.panel = ctx._host.panel if hasattr(ctx, "_host") else ctx.panel  # the panel clicked
        # A panel's own menu (its ⋯, or a right-click in it): "This panel" (Close, Move
        # to…) at its end. Shown while the shell asks the panel for it (Shell.own_menu).
        self.own = own or (qmenu is None and getattr(self.shell, "own_menu", None) == (self.panel or {}).get("id"))
        # A popup is held by its parent's window, never a child: a native child can't hold
        # one (Qt: "must be a top level window", and no menu), and a child is made native
        # without saying so when one beside it is (a monitor's picture, the engine's
        # window), as a panel's list in a window of the shell's can be.
        if parent is not None and not parent.isWindow():
            parent = parent.window()
        self.q = qmenu if qmenu is not None else QtWidgets.QMenu(parent)
        self.q.setToolTipsVisible(True)
        self.help_page = help
        if help:
            self.q.setProperty(PAGE, help)
        self.subs = []
        if heading:
            self.section(heading)

    # What goes in.

    def command(self, name, /, title=None, why=None, checked=None, **args):
        """Action `name` (its own title, or `title` as this menu names it) with its key; `why`
        grays it, said on hover; `checked` makes it a tick box; `args` go to it."""
        a = A.ACTIONS.get(name)
        if a is None:
            return None
        title = title or a.title
        key = self.shell.key_text(name)
        q = self.q.addAction(f"{title}\t{key}" if key else title)
        q.setData(name)
        if title != a.title:
            q.setToolTip(a.title)
        if checked is not None:
            q.setCheckable(True)
            q.setChecked(bool(checked))
        if why:
            q.setEnabled(False)
            q.setToolTip(TX.tr("{command}: {why}", command=a.title, why=why))
        q.triggered.connect(lambda _=False, name=name, args=args: self.run(name, args))
        return q

    def do(self, title, fn, why=None, icon=None, checked=None, key=""):
        """An entry that is not a command of its own (a color swatch, a column to show):
        F1 on it gives the menu's help."""
        q = self.q.addAction(icon, f"{title}\t{key}" if key else title) if icon is not None else self.q.addAction(f"{title}\t{key}" if key else title)
        if checked is not None:
            q.setCheckable(True)
            q.setChecked(bool(checked))
        if why:
            q.setEnabled(False)
            q.setToolTip(why)
        q.triggered.connect(lambda _=False: fn())
        return q

    def none(self, text=None):
        self.q.addAction(text or TX.trc("nothing to list", "None")).setEnabled(False)

    def sub(self, title, help=None):
        s = Menu(self.ctx, None, help=help or self.help_page, thing=self.thing, qmenu=self.q.addMenu(title))
        self.subs.append(s)
        return s

    def choice(self, title, options, current, fn):
        """A submenu of `options` [(value, label)], the one that is `current` ticked;
        picking one calls fn(value)."""
        s = self.sub(title)
        group = QtGui.QActionGroup(s.q)
        for value, label in options:
            q = s.do(label, lambda v=value: fn(v), checked=value == current)
            group.addAction(q)
        return s

    def sep(self):
        self.q.addSeparator()

    def section(self, text):
        self.q.addSection(text)

    def run(self, name, args):
        if hasattr(self.ctx, "_host"):
            self.ctx.run(name, **args)
        else:
            A.run(A.Context(self.shell, self.panel), {"action": name, "args": args})

    # Out.

    def finish(self):
        """The entries panels and scripts added for this place, then Help last."""
        added = [e for e in registry.menu_entries.values() if e.place == self.place and e.action in A.ACTIONS]
        shown = []
        for e in added:
            try:
                if e.when is None or e.when(self.thing):
                    shown.append(e)
            except Exception:  # noqa: BLE001 - a script's test that fails leaves its entry out
                pass
        if shown:
            self.sep()
            for e in shown:
                self.command(e.action, TX.shown(e.title))
        pid = (self.panel or {}).get("id")
        if self.own and pid in self.shell.widgets:
            self.sep()
            sub = self.sub(TX.tr("This panel"))
            self.shell.panel_entries(sub, pid, QtGui.QCursor.pos())
        if self.help_page:
            self.sep()
            key = self.shell.key_text("help.context")
            page = self.help_page
            q = self.q.addAction(f"{help_title(page)}\t{key}" if key else help_title(page))
            q.triggered.connect(lambda: A.run(A.Context(self.shell, self.panel), {"action": "help.show", "args": {"page": page}}))
        for s in self.subs:
            if s.q.isEmpty():
                s.none()

    def exec(self, at):
        """Show it at global point `at` (the clicked panel focused first), kept on screen."""
        self.finish()
        pid = (self.panel or {}).get("id")
        if pid in self.shell.widgets and self.shell.focused != pid and self.panel["kind"] not in ("buttonbar", "toolband"):
            self.shell.focus(pid)
        return self.q.exec(fit_on_screen(at, self.q.sizeHint()))


def action_of(q):
    """The command a menu entry runs, or None."""
    name = q.data() if q is not None else None
    return name if isinstance(name, str) and name in A.ACTIONS else None


def page_of(menu):
    """The help page F1 gives in `menu` off a command: its own, or its parent menu's."""
    m = menu
    while isinstance(m, QMENU):
        p = m.property(PAGE)
        if p:
            return p
        m = m.parentWidget()
    return None


def swatches(menu, current, choose, other=None, items=None):
    """Color swatches into a Menu: `items` [(name, hex)], ticked at `current`."""
    for name, hexa in items:
        pix = QtGui.QPixmap(12, 12)
        pix.fill(QtGui.QColor(hexa))
        menu.do(TX.tr(name), lambda h=hexa: choose(h), icon=QtGui.QIcon(pix), checked=(current == hexa) if current is not None else None)
    if other is not None:
        menu.do(TX.tr("Other…"), other)
    menu.do(TX.trc("no color", "None"), lambda: choose(None))
