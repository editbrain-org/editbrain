"""Registries: how new features come in without changing the engine.

A feature is commands, annotation types, timeline lanes and interface panels,
registered by name. The engine stores and streams the data (annotations, properties)
and never needs to know what it means; the UI, scripts and AI find features here and
use them the same way.

    from editbrain import registry
    registry.load("python/plugins/beats.py")
    registry.run("beats.mark", engine, track=a1, start=0, end=10 * f, every=24 * f)
    registry.lane("beats").spans(engine, sequence, a1, 0, 10 * f)

Names are namespaced by their plugin ("beats.mark"); "editbrain." is kept for the
built-in ones.

A panel kind is a class the interface builds a panel of, wherever a layout puts one
(see Panel). A plugin file loaded again (load(path, reload=True)) takes back all it
registered first, so an edited file replaces itself.
"""

import importlib.util
import os
import sys
from dataclasses import dataclass, field

from . import text as TX


@dataclass
class Command:
    name: str
    fn: object
    doc: str = ""

    def __call__(self, engine, **args):
        return self.fn(engine, **args)


@dataclass
class AnnotationType:
    """An annotation kind and what its props hold, for anything that shows or edits it."""
    kind: str
    doc: str = ""
    fields: dict = field(default_factory=dict)  # prop name -> description


@dataclass
class Span:
    """Something a lane draws: a point (dur 0) or range in timeline time, with a label
    and whatever else the lane wants to hand its view."""
    start: int
    dur: int
    label: str = ""
    data: dict = field(default_factory=dict)


@dataclass
class Lane:
    """A row of information under a track, from a provider:
    provider(engine, sequence, track, start, end) -> [Span]."""
    name: str
    provider: object
    doc: str = ""

    def spans(self, engine, sequence, track, start, end):
        return self.provider(engine, sequence, track, start, end)


class Panel:
    """A panel kind: subclass it and register it with @panel. The interface makes one
    for every panel of the kind a layout holds, in its own process, and calls:

    - build() once, for the panel's widget (a Qt widget, which the panel owns);
    - on_event(event) for each of the engine's state events (editbrain.v1 stream
      Event: status, transport, project, view, preference), in order, from one subscription the
      interface shares;
    - on_theme() when the theme changes (ctx.theme has the new values; the widget is
      repainted after);
    - state() before the panel is rebuilt (its file edited, reloaded) and restore(s)
      on the new one, so it carries on where it was; close() when it goes;
    - on_resizing(True) when a drag starts that resizes the panels, and
      on_resizing(False) when it ends: a panel slow to resize (one the engine presents
      a picture into) can blank meanwhile and take its new size once, on the drop.

    self.ctx holds what it may use: engine (the Python client), theme (colors, fonts
    and sizes by name), monitors (the source and record monitors as the bars show
    them), args (this panel's own settings, kept in the layout: ctx.set_args to change
    them) and say(text) for the status bar. An error in any of these is caught and
    shown in the panel's place, and the rest of the interface carries on.

    Methods marked @panel_action are actions, run alike from keys, menus, the palette
    and scripts with a panel of the kind focused (else the first one open); `keys`
    binds keys to them in the kind's own keymap section, tried before the global one.
    """

    title = ""
    keys = {}
    # A panel of controls set scrolls = True: squeezed smaller than they need, they
    # scroll rather than crush (a panel showing a picture or a list scrolls itself).
    scrolls = False

    def __init__(self, ctx):
        self.ctx = ctx

    def build(self):
        raise NotImplementedError("a panel builds its widget")  # not text

    def on_event(self, event):
        pass

    def on_theme(self):
        pass

    def state(self):
        return {}

    def restore(self, state):
        pass

    def on_resizing(self, resizing):
        pass

    def header(self):
        """The panel's view controls, for its header (docs/design-guide.md, rule 3): a
        widget shown right of its tabs while it is the one showing, or None. Asked once."""
        return None

    def more_menu(self, at):
        """The panel's own right-click menu, shown at global point `at` from the ⋯ in its
        header; True if it showed one (else the ⋯ shows its tab's menu)."""
        return False

    def close(self):
        pass


@dataclass
class PanelAction:
    name: str
    title_as: object  # as declared: the English, or a function giving it in the language
    method: str
    doc_as: object = ""
    repeat: bool = False

    @property
    def title(self):
        """Its title in the language chosen (editbrain.text)."""
        return TX.shown(self.title_as)

    @property
    def doc(self):
        return TX.shown(self.doc_as)


@dataclass
class PanelKind:
    kind: str
    title: str
    cls: type
    doc: str = ""
    actions: list = field(default_factory=list)
    file: str = ""

    @property
    def shown(self):
        """The title in the person's language (`title` is the English one, as declared)."""
        title = self.title
        return TX.tr(title)


@dataclass
class MenuEntry:
    place: str
    action: str
    title: str = ""
    when: object = None


commands = {}
annotation_types = {}
lanes = {}
panels = {}
menu_entries = {}  # "place action" -> MenuEntry
loaded = {}
failed = {}  # a plugin file that did not load: its error
_loading = []  # the file being loaded, whose registrations these are
_owner = {}  # (table name, name) -> the file that registered it


def _named(name, table, what):
    if name in table:
        raise ValueError(f"{what} {name!r} is already registered")  # not text
    if _loading:
        _owner[(what, name)] = _loading[-1]
    return name


def command(name, doc=None):
    """Decorator: register fn(engine, **args) as command `name`."""
    def reg(fn):
        commands[_named(name, commands, "command")] = Command(name, fn, doc or (fn.__doc__ or "").strip())
        return fn
    return reg


def annotation_type(kind, doc="", fields=None):
    annotation_types[_named(kind, annotation_types, "annotation type")] = AnnotationType(kind, doc, fields or {})
    return annotation_types[kind]


def lane(name, doc=None):
    """Decorator when given a name to register: provider(engine, sequence, track, start,
    end) -> [Span]. Called with just a name that is registered, returns that lane."""
    if name in lanes and doc is None:
        return lanes[name]

    def reg(fn):
        lanes[_named(name, lanes, "lane")] = Lane(name, fn, doc or (fn.__doc__ or "").strip())
        return fn
    return reg


def panel(kind, title=None, doc=None):
    """Decorator: register a Panel subclass as panel kind `kind` ("beats.grid"; plain
    names are the interface's own)."""
    def reg(cls):
        if not (isinstance(cls, type) and issubclass(cls, Panel)):
            raise TypeError(f"panel {kind!r}: register a subclass of registry.Panel")  # not text
        actions = []
        for attr in dir(cls):
            a = getattr(getattr(cls, attr), "_panel_action", None)
            if a is not None:
                actions.append(PanelAction(a[0], a[1], attr, TX.doc_of(getattr(cls, attr)), a[2]))
        panels[_named(kind, panels, "panel")] = PanelKind(kind, title or cls.title or kind, cls, doc or (cls.__doc__ or "").strip(), actions,
                                                          _loading[-1] if _loading else "")
        return cls
    return reg


def panel_action(name, title, repeat=False):
    """Decorator for a Panel method: an action `name` run on the panel."""
    def mark(fn):
        fn._panel_action = (name, title, repeat)
        return fn
    return mark


def menu_entry(place, action, title="", when=None):
    """Add action `action` to the right-click menu at `place` ("timeline.clip",
    "bin.row", ...: editbrain_shell.menus.PLACES lists them), shown with its key before
    the menu's Help line; `title` names it there (else its own title), and `when(thing)`,
    given what was clicked, says whether it is shown."""
    key = f"{place} {action}"
    menu_entries[_named(key, menu_entries, "menu entry")] = MenuEntry(place, action, title, when)


def _forget(path):
    """Take back everything file `path` registered."""
    tables = {"command": commands, "annotation type": annotation_types, "lane": lanes, "panel": panels, "menu entry": menu_entries}
    for (what, name), owner in list(_owner.items()):
        if owner == path:
            tables[what].pop(name, None)
            del _owner[(what, name)]


def owned(path):
    """The names file `path` registered, as (what, name)."""
    return [k for k, owner in _owner.items() if owner == path]


def run(name, engine, **args):
    if name not in commands:
        raise KeyError(f"no command {name!r}; registered: {', '.join(sorted(commands))}")  # not text
    return commands[name](engine, **args)


def load(path, reload=False):
    """Import a plugin file (or every .py file in a folder); it registers what it adds.
    reload: a file loaded before is taken back and loaded again. A file that fails is
    left registering nothing, its error in `failed`, and raises."""
    paths = [os.path.join(path, f) for f in sorted(os.listdir(path)) if f.endswith(".py") and not f.startswith("_")] if os.path.isdir(path) else [path]
    for p in paths:
        p = os.path.abspath(p)
        if p in loaded and not reload:
            continue
        _forget(p)
        loaded.pop(p, None)
        failed.pop(p, None)
        name = "editbrain_plugin_" + os.path.splitext(os.path.basename(p))[0]
        spec = importlib.util.spec_from_file_location(name, p)
        mod = importlib.util.module_from_spec(spec)
        _loading.append(p)
        try:
            sys.modules[name] = mod
            # From the source every time, never __pycache__: it is matched by size and
            # whole-second time, so a quick edit of the same length would load the old code.
            with open(p, "rb") as f:
                exec(compile(f.read(), p, "exec"), mod.__dict__)
        except BaseException as e:
            _forget(p)
            sys.modules.pop(name, None)
            failed[p] = e
            raise
        finally:
            _loading.pop()
        loaded[p] = mod
    return [loaded[os.path.abspath(p)] for p in paths]


# Built in: the items on a track, and anything flagged out of sync, as lanes.

@lane("editbrain.items")
def _items(engine, sequence, track, start, end):
    """The track's items: media, where they come from, and any slip or sync flag."""
    seq = engine.timeline(sequence, start, end, tracks=[track])
    t = next(t for t in seq["tracks"] if t["id"] == track)
    out = []
    for i in t["items"]:
        media = (i.get("plays") or {}).get("media", "")
        out.append(Span(i["start"], i["dur"], media.rsplit("#", 1)[-1], dict(item=i["id"], source_in=i["source_in"], slip=i["slip"],
                                                                             out_of_sync=i["props"].get("editbrain.out_of_sync"))))
    return out


@lane("editbrain.out_of_sync")
def _out_of_sync(engine, sequence, track, start, end):
    """Items flagged out of sync, labeled by how far, in frames."""
    from editbrain.client import frame_flicks
    seq = engine.timeline(sequence, start, end, tracks=[track])
    f = frame_flicks(tuple(seq["rate"]))
    t = next(t for t in seq["tracks"] if t["id"] == track)
    return [Span(i["start"], i["dur"], f"{i['props']['editbrain.out_of_sync'] / f:+g}", dict(item=i["id"]))
            for i in t["items"] if "editbrain.out_of_sync" in i["props"]]
