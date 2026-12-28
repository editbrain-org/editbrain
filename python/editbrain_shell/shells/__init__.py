"""The shell's faces (docs/second-shells.md): Classic, the shell as it has always been,
and the others, each a layout of panels plus what it adds to the main window.

A face is a `Face` registered here by name. The layout in use says its face
(`"face": "paper"`; none is Classic), so a named layout of another face switches to it,
and a script switches face by setting `shell.layout` as it switches layout. Each face's
layout as it was last left is kept in `shell.face_layouts`, so a face comes back as it
was. The switch keeps the main window where it is, and waits for play to stop.

    @register
    class Paper(Face):
        name, title = "paper", "Paper"
        def default(self): ...           # its factory layout
        def install(self, shell, window): ...
        def remove(self, shell, window): ...
"""

import os

from editbrain import text as TX
from .. import actions as A
from .. import icons as I
from .. import layout as L
from ..actions import action

CLASSIC = "classic"
FACE_LAYOUTS = "shell.face_layouts"  # preference: {face name: its layout as last left}

FACES = {}  # name: Face, in the order registered (the menu's order)


class Face:
    """One face of the shell. The base is Classic's: today's factory layout, nothing
    added to the window, the theme as chosen."""

    name, title = CLASSIC, TX.tr_later("Classic")
    theme = {}  # its changes to the theme's values ({"colors", "sizes"}), laid over the theme chosen in Settings

    def default(self, shell):
        """Its factory layout."""
        return L.default()

    def install(self, shell, window):
        """Add what the face has beyond its panels to the main window."""

    def remove(self, shell, window):
        """Take away what install added."""

    def built(self, shell, layout):
        """After every layout applied while it is the face in use: its own parts of the
        layout (its drawers) built again."""

    def snapshot(self, shell, layout):
        """The layout as shown, with its own parts added (its drawers)."""
        return layout

    def opening(self, shell, panel):
        """A panel not open yet, about to be opened: its Host if the face opens it its own
        way (in a drawer), else None for the shell's way."""
        return None

    # A face whose bin area is a column beside its own work (Flow's canvas, Paper's pages):
    # a lit button on the tool strip clicked again closes it, giving that work its width.
    bins_close = False

    def fitted(self, layout):
        """The layout made fit for the face before it is built (one saved before the face
        needed something). As it is, here."""
        return layout

    def revealing(self, shell, host):
        """A panel about to be brought forward: the face shows it if it holds it (its
        drawer out)."""

    def chosen(self, shell):
        """The item ids chosen in it, to carry across a switch: the timeline's."""
        tl = _timeline(shell)
        return sorted(tl.selected) if tl is not None else []

    def timeline_chose(self, shell, ids):
        """The timeline's items chosen are now `ids` (the timeline tells every face; one with
        its own view of the cut follows)."""

    def give_chosen(self, shell, ids):
        """Items chosen in the face being left, chosen here too."""
        tl = _timeline(shell)
        if tl is not None and ids:
            tl.select([{"id": i} for i in ids])


def _timeline(shell):
    return next((h.instance for h in shell.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)


def register(cls):
    FACES[cls.name] = cls()
    return cls


register(Face)


def face_of(layout):
    """The face a layout is for: its "face", Classic when it says none or one not here."""
    name = (layout or {}).get("face") or CLASSIC
    return name if name in FACES else CLASSIC


def stamped(layout, name):
    """The layout marked as the face's: Classic's carry no mark, so they read as before."""
    out = dict(layout)
    out.pop("face", None)
    if name != CLASSIC:
        out["face"] = name
    return out


def follow(shell, layout):
    """After a layout is applied: the face it is for put in place of the one before, and
    its own parts built."""
    name = face_of(layout)
    old = getattr(shell, "face", CLASSIC)
    if not shell.windows:
        shell.face = name
        return
    if name != old:
        FACES[old].remove(shell, shell.windows[0])
        shell.face = name
        if FACES[old].theme or FACES[name].theme:
            shell.load_theme()
        FACES[name].install(shell, shell.windows[0])
    FACES[name].built(shell, layout)


def current(shell):
    return FACES[getattr(shell, "face", CLASSIC)]


def snapshot(shell, layout):
    """The layout as shown, marked as the face's and with the face's own parts."""
    return stamped(current(shell).snapshot(shell, layout), getattr(shell, "face", CLASSIC))


def dressed(shell, theme):
    """The theme chosen with the face in use's look laid over it."""
    look = current(shell).theme
    if not look:
        return theme
    from .. import theme as T
    return T.Theme({"name": theme.name, "colors": theme.colors | (look.get("colors") or {}), "fonts": theme.fonts,
                    "sizes": theme.sizes | (look.get("sizes") or {})}, theme.source)


def opening(shell, panel):
    return current(shell).opening(shell, panel)


def fitted(layout):
    """The layout as the face it is for needs it (Face.fitted)."""
    return FACES[face_of(layout)].fitted(layout) if face_of(layout) in FACES else layout


def with_bin_column(layout, closed=False):
    """A layout with no Bins panel given the bin area as a column on the right of its first
    page, as the tool strip shows it; `closed`, the column closed until Bins or a tool is chosen. A layout with
    a Bins panel is unchanged."""
    import copy
    if any(p.get("kind") == "bins" for p in L.panels(layout)) or not layout.get("windows"):
        return layout
    out = copy.deepcopy(layout)
    page = out["windows"][0]["pages"][0]
    column = L.stack(L.bin_area(L.panel("bins", "bins", TX.tr_later("Bins"))))
    if closed:
        column["closed"] = True
    page["root"] = L.split("h", [page["root"], column], [2300, 560])
    return out


def revealing(shell, host):
    current(shell).revealing(shell, host)


def use(shell, name):
    """Switch to the face `name`: the one left kept as it is, the new one as it was left
    (else its factory layout). The main window stays where it is; while playing, the
    switch waits for play to stop."""
    if name not in FACES:
        raise RuntimeError(TX.tr("no shell {name} (Window ▸ Layouts lists them)", name=repr(name)))
    now = getattr(shell, "face", CLASSIC)
    if name == now:
        return
    kept = shell.engine.preferences(FACE_LAYOUTS).get(FACE_LAYOUTS) or {}
    kept[now] = stamped(L.lasting(shell.snapshot()), now)
    shell.engine.set_preference(FACE_LAYOUTS, kept)
    layout = kept.get(name)
    if not layout or L.check(layout):
        layout = FACES[name].default(shell)
    layout = FACES[name].fitted(layout)  # before the open bins are carried: their Bins panel there
    # Carried across: the open bins (from a face that has bins), and what is chosen.
    bins = open_bins(kept[now])
    if bins is not None:
        layout = with_bins(layout, bins)
    chosen = FACES[now].chosen(shell)
    if shell.playing:
        shell.say(TX.tr("{title} once play stops", title=TX.tr(FACES[name].title)))
    shell.apply(stamped(layout, name), wait=True)
    if chosen:
        from PySide6 import QtCore
        QtCore.QTimer.singleShot(400, lambda: FACES[getattr(shell, "face", CLASSIC)].give_chosen(shell, chosen))


def open_bins(layout):
    """The bins open in a layout (their panels), or None if it has no Bins panel at all
    (a face without bins carries none, and takes none away)."""
    tabs = list(L.panels(layout))
    if not any(t.get("kind") == "bins" for t in tabs):
        return None
    return [t for t in tabs if t.get("kind") == "bin"]


def with_bins(layout, bins):
    """The layout with exactly `bins` open, beside its Bins panel."""
    import copy
    out = copy.deepcopy(layout)
    home = None
    for w in out["windows"]:
        for root in L.roots(w):
            for _, g in L.groups(root):
                g["tabs"] = [t for t in g["tabs"] if t.get("kind") != "bin"]
                if home is None and any(t.get("kind") == "bins" for t in g["tabs"]):
                    home = g
    if home is None:
        return layout
    home["tabs"] += [dict(b) for b in bins]
    for w in out["windows"]:
        for root in L.roots(w):
            for _, g in L.groups(root):
                g["current"] = max(0, min(g["current"], len(g["tabs"]) - 1))
    # Groups left empty (a group of bins alone) are taken away.
    for w in out["windows"]:
        for p in w["pages"]:
            p["root"] = L._tidy(p["root"]) or p["root"]
        for k in list((w.get("drawers") or {})):
            w["drawers"][k] = L._tidy(w["drawers"][k]) or w["drawers"][k]
    return out


def fill_menu(shell, menu):
    """Window ▸ Layouts: each face at its top, the one in use ticked, then a line."""
    for q in [q for q in menu.actions() if q.property("editbrain_face")]:
        menu.removeAction(q)
        q.deleteLater()
    now = getattr(shell, "face", CLASSIC)
    first = menu.actions()[0] if menu.actions() else None
    for name, f in FACES.items():
        q = menu.addAction(TX.tr(f.title))
        q.triggered.connect(lambda _=False, n=name: A.run(A.Context(shell, shell.focused_panel()),
                                                           {"action": "shell.use_face", "args": {"name": n}}))
        q.setCheckable(True)
        q.setChecked(name == now)
        q.setData("shell.use_face")  # F1 on it: its help
        q.setProperty("editbrain_face", True)
        menu.insertAction(first, q)
    line = menu.insertSeparator(first)
    line.setProperty("editbrain_face", True)


@action("shell.use_face", "Use a shell")
def use_face(ctx, name):
    """Switch to another of the shell's faces (Window ▸ Layouts lists them), as a
    layout is switched: the cut, its frame, the source clip and its marks go on as they
    were; each face comes back as it was left."""
    use(ctx.shell, name)


A.NOT_IN_BAR["shell.use_face"] = ("args", "", "takes a name; Window ▸ Layouts lists each")  # not text
I.NOT_BUTTONS["shell.use_face"] = "takes a name; switched from the menu only"  # not text


from . import modern  # noqa: E402,F401  (registers Modern)
from . import flow  # noqa: E402,F401  (registers Flow)
from . import workspace  # noqa: E402,F401  (registers Workspace)

# Faces not shown yet: in the code and held by their checks, left out of the program
# until they are ready (Paper: until the rest has been tested). EDITBRAIN_SHOW_FACES,
# their names with spaces between, loads them, as the checks' runners do. One left out
# has no panels, commands, help or menu entry, and a layout kept for it is not used.
HIDDEN = ("paper",)
SHOW_FACES = "EDITBRAIN_SHOW_FACES"

if "paper" in os.environ.get(SHOW_FACES, "").split():
    from . import paper  # noqa: E402,F401  (registers Paper)
L.HIDDEN_FACES = {name for name in HIDDEN if name not in FACES}
