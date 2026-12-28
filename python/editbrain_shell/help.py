"""Help: the Help panel's pages, what F1 shows, and its actions any key, menu or script
runs. The Help panel (kinds/help.py) is a tab beside Bins; F1 opens it on the help of
the control under the pointer if it has some, else on the focused panel's page; Shift+F1
on the contents. The first time Help opens, it opens on Getting started.

Pages, by id (links in a page are help:<id>):
    start                Getting started (docs/help/start.md)
    task/<name>          a task (docs/help/tasks/<name>.md)
    panel/<kind>         a kind of panel: docs/help/panels/<kind>.md (else the kind's own
                         doc), then its keys and its commands as the keymap has them now
    action/<name>        a command: its title and doc, its keys, its menu
    keys                 every key and gesture (docs/keys-and-mouse.md)

A widget names its help with tag(widget, name): an action's name or a page id. F1 over
it (or over anything inside it) shows that; a menu item's is its action's.

A page a tutorial video teaches links to it under its title (links tutorial:<name>):
docs/help/tutorials.json lists them, made by scripts/publish_tutorials.py; a link plays
the copy installed beside docs/ (tutorials/<name>.mp4) if there is one, else the one on
the project's GitHub release."""

import json
import os
import re

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain.text import tr, tr_later, trn

from . import actions as A
from . import layout as L
from .actions import action

PANEL = "help"
PREF = "shell.help"  # {"seen": true} once Help has been opened
TAG = "editbrain_help"  # a widget's help: an action's name or a page id
DOCS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs"))
HELP = os.path.join(DOCS, "help")
KEYS_FILE = os.path.join(DOCS, "keys-and-mouse.md")
TUTORIALS_FILE = os.path.join(HELP, "tutorials.json")
TUTORIALS_DIR = os.path.join(os.path.dirname(DOCS), "tutorials")  # where an install puts the videos
# By these names in the code; shown through tr().
SECTIONS = (tr_later("Getting started"), tr_later("Tasks"), tr_later("Panels"), tr_later("Keys and mouse"), tr_later("Commands"))


def tag(widget, name):
    """Name a widget's help (an action or a page id) for F1 over it; returns it."""
    widget.setProperty(TAG, name)
    return widget


class Page:
    def __init__(self, id, title, section, text):
        self.id, self.title, self.section = id, title, section
        self._text = text  # Markdown, or a function making it

    def text(self):
        if callable(self._text):
            self._text = self._text()
        return self._text


def read(path):
    """A help file's title (its first "# " line) and the rest."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), os.path.basename(path)[:-3])
    body = "\n".join(ln for ln in lines if not ln.startswith("# ")).strip()
    return title, body


def tutorials():
    """The tutorial videos, by name: {"title", "help" (the page it teaches), "seconds",
    "url" (its copy online)}; none when the list isn't there."""
    try:
        with open(TUTORIALS_FILE, encoding="utf-8") as f:
            return json.load(f).get("videos") or {}
    except (OSError, ValueError):
        return {}


def watch(pid):
    """The line under a page's title linking to the tutorials that teach it, or ""."""
    vids = [(n, v) for n, v in tutorials().items() if v.get("help") == pid]
    if not vids:
        return ""
    links = ", ".join(f"[{v['title']}](tutorial:{n}) ({int(v['seconds']) // 60}:{int(v['seconds']) % 60:02d})" for n, v in vids)
    return trn("**Watch the tutorial:** {links}", "**Watch the tutorials:** {links}", len(vids), links=links) + "\n\n"


def tutorial_url(name):
    """Where tutorial `name` plays from: its installed copy, else its copy online (None
    for a name not in the list)."""
    v = tutorials().get(name)
    if not v:
        return None
    local = os.path.join(TUTORIALS_DIR, f"{name}.mp4")
    if os.path.exists(local):
        return QtCore.QUrl.fromLocalFile(local)
    return QtCore.QUrl(v["url"]) if v.get("url") else None


def files(sub):
    d = os.path.join(HELP, sub)
    return sorted(f for f in os.listdir(d) if f.endswith(".md")) if os.path.isdir(d) else []


def pages(shell):
    """Every page, by id, in contents order."""
    out = {}
    title, body = read(os.path.join(HELP, "start.md"))
    out["start"] = Page("start", title, SECTIONS[0], f"# {title}\n\n{watch('start')}{body}")
    for f in files("tasks"):
        title, body = read(os.path.join(HELP, "tasks", f))
        pid = "task/" + f[:-3]
        out[pid] = Page(pid, title, SECTIONS[1], f"# {title}\n\n{watch(pid)}{body}")
    for kind in sorted(registry.panels, key=lambda k: registry.panels[k].shown.lower()):
        pid = "panel/" + kind
        out[pid] = Page(pid, registry.panels[kind].shown, SECTIONS[2], lambda kind=kind: panel_text(shell, kind))
    title, body = read(KEYS_FILE)
    for face in L.HIDDEN_FACES:  # a face not loaded: its section of the keys left out
        body = re.sub(rf"(?ms)^## The {face.capitalize()} shell\n.*?(?=^## |\Z)", "", body)
    starting = tr("The starting keys. Yours, as you have changed them, are on each panel's page.")
    out["keys"] = Page("keys", title, SECTIONS[3], f"# {title}\n\n{starting}\n\n{body}")
    for name in sorted(A.ACTIONS, key=lambda n: A.ACTIONS[n].title.lower()):
        pid = "action/" + name
        out[pid] = Page(pid, A.ACTIONS[name].title, SECTIONS[4], lambda name=name: action_text(shell, name))
    return out


def kind_of_action(name):
    return next((k for k, v in registry.panels.items() if any(a.name == name for a in v.actions)), None)


def keys_text(shell, name):
    """An action's keys as the keymap has them now: "Ctrl+K", "U (in the timeline)"."""
    out = []
    for section, key in A.keys_for(shell.keymap, name):
        shown = A.shown(key)
        if section != "anywhere":
            shown = tr("{key} (in {panel})", key=shown, panel=(registry.panels[section].shown if section in registry.panels else section).lower())
        out.append(shown)
    return ", ".join(out)


def cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def panel_text(shell, kind):
    k = registry.panels[kind]
    path = os.path.join(HELP, "panels", kind + ".md")
    if os.path.exists(path):
        title, body = read(path)
    else:
        title, body = k.shown, k.doc
    out = [f"# {title}", "", watch("panel/" + kind) + body, ""]
    keys = sorted((shell.keymap.get(kind) or {}).items(), key=lambda kb: (len(kb[0]), kb[0]))
    if keys:
        out += ["## " + tr("Your keys here"), "", tr("Keys of this panel's own, as your keymap has them; the keys that work anywhere are on [Keys and mouse](help:keys)."), "",
                f"| {tr('Key')} | |", "| --- | --- |"]
        for key, b in keys:
            name = b if isinstance(b, str) else b.get("action")
            a = A.ACTIONS.get(name)
            out.append(f"| {A.shown(key)} | [{cell(a.title)}](help:action/{name}) |" if a else f"| {A.shown(key)} | {name} |")
        out.append("")
    if k.actions:
        out += ["## " + tr("Commands"), "", f"| {tr('Command')} | {tr('Keys')} |", "| --- | --- |"]
        for pa in sorted(k.actions, key=lambda pa: pa.title.lower()):
            out.append(f"| [{cell(pa.title)}](help:action/{pa.name}) | {keys_text(shell, pa.name)} |")
        out.append("")
    return "\n".join(out)


def menu_of(shell, name):
    """The menu an action is in, down its submenus ("File ▸ Export"), or ""."""
    for q, n in shell.menu_items:
        if n == name:
            try:
                titles, m = [], q.parent()
                while isinstance(m, QtWidgets.QMenu):
                    titles.insert(0, m.title().replace("&", ""))
                    m = m.parent()
                return " ▸ ".join(titles)
            except RuntimeError:  # its window was closed
                continue
    return ""


def action_text(shell, name):
    a = A.ACTIONS[name]
    out = [f"# {a.title}", "", a.doc or "", ""]
    keys = keys_text(shell, name)
    out.append(tr("**Keys:** {keys}", keys=keys) if keys else tr("**Keys:** none (the Keyboard panel puts one on it)"))
    out.append("")
    menu = menu_of(shell, name)
    if menu:
        out += [tr("**Menu:** {menu}", menu=menu), ""]
    elif name in A.NOT_IN_BAR:  # not in the menu bar: where it lives
        out += [tr("**Where:** {place}", place=A.NOT_IN_BAR[name][2]), ""]
    kind = kind_of_action(name)
    if kind:
        out += [tr("**Panel:** [{panel}](help:panel/{kind}), on the one focused (else the one used last)", panel=registry.panels[kind].shown, kind=kind), ""]
    out += [tr("Also in the command palette (Ctrl+K). Its name, for scripts and keymaps: `{name}`.", name=name)]
    return "\n".join(out)


def search(all_pages, text):
    """The pages every word of `text` is in, those with it in their title first."""
    words = text.lower().split()
    if not words:
        return []
    found = []
    for p in all_pages.values():
        title = p.title.lower()
        body = p.text().lower()
        if all(w in title or w in body for w in words):
            found.append((not all(w in title for w in words), p.section != SECTIONS[1], p.section == SECTIONS[4], title, p.id))
    return [f[-1] for f in sorted(found)]


def context(shell, at=None):
    """The page F1 shows: the help of the widget at `at` (else the pointer) or one it
    is in, if any; else the focused panel's; else Getting started."""
    w = QtWidgets.QApplication.widgetAt(at if at is not None else QtGui.QCursor.pos())
    while w is not None:
        name = w.property(TAG)
        if name:
            return f"action/{name}" if name in A.ACTIONS else name
        w = w.parentWidget()
    p = shell.focused_panel()
    if p is not None and p["kind"] in registry.panels and p["kind"] != PANEL:
        return "panel/" + p["kind"]
    return "start"


def show(ctx, page=None):
    """The Help panel, a tab beside the Bins panel (opened there if the layout has
    none), on `page`; returns its panel."""
    sh = ctx.shell
    before = sh.focused if sh.focused != PANEL else None
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": tr("Help")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    g = sh.group_of(PANEL) if h is not None else None
    behind = g.currentWidget() if g is not None and g.currentWidget() is not h else None
    sh.show_panel(PANEL)
    if h is None or h.instance is None:
        raise RuntimeError(tr("the Help panel did not open"))
    if before is not None:
        h.instance.came_from = (before, behind.panel["id"] if behind is not None else None)
    try:
        seen = (sh.engine.preferences(PREF).get(PREF) or {}).get("seen")
        if not seen:
            sh.engine.set_preference(PREF, {"seen": True})
            page = "start"  # the first time, Getting started
    except Exception as e:  # noqa: BLE001
        sh.say(tr("help: {error}", error=e))
    if page is not None:
        h.instance.open(page)
    return h


@action("help.context", "Help")
def help_context(ctx):
    """Help on what you are at: the control under the pointer if it has some (a
    button's command), else the focused panel. The first time, Getting started."""
    show(ctx, context(ctx.shell))


@action("help.contents", "Help contents")
def help_contents(ctx):
    """The Help panel on its contents: Getting started, tasks, panels, keys and every
    command, with a search box (Ctrl+F there)."""
    h = show(ctx, "start")
    h.instance.find(clear=True)


@action("help.show", "Help on a page")
def help_show(ctx, page):
    """The Help panel on `page`: "start", "task/<name>", "panel/<kind>",
    "action/<name>" or "keys"."""
    show(ctx, page)
