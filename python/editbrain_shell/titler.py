"""The Titler's shell side (docs/titler-spec.md): titles as vector documents the engine
draws (crates/titler), each kept on a title clip in a bin (its editbrain.titler
property) and read from there by every item cut from it, so editing a title changes
every use. The Titler panel (kinds/titler.py) edits one. The engine makes a title, its
file, its presets and its scripts (MakeTitle and the commands beside it); the actions
here ask it and show what it made."""

import os
import copy
import json

from editbrain import text as TX
from .actions import action

PROP = "editbrain.titler"
PANEL = "titler"


def text_layer(content=None, lid="text1", y=0.0):
    return {"type": "text", "id": lid, "content": TX.tr("Title") if content is None else content,
            "style": {"font_family": "Inter", "font_weight": 700, "size": 0.08},  # not text
            "transform": {"anchor": "center", "position": [0.0, y]}, "fill": "#ffffff",
            "shadow": {"offset": [0.003, -0.003], "blur": 0.006, "opacity": 0.5}}


def shape_layer(lid="shape1"):
    return {"type": "shape", "id": lid, "shape": "rounded_rect", "geometry": {"size": [0.6, 0.12], "radius": 0.015},
            "transform": {"position": [0.0, -0.3]}, "fill": "#2E6FD9cc"}


def doc_of(engine, clip):
    """Title clip `clip`'s document (a copy), or None if it isn't a Titler title."""
    try:
        o = engine.objects(ids=[clip])
    except Exception:  # noqa: BLE001
        return None
    d = o[0]["props"].get(PROP) if o else None
    return copy.deepcopy(d) if isinstance(d, dict) else None


def unique_id(doc, base):
    ids = set()

    def walk(ls):
        for l in ls:
            ids.add(l.get("id"))
            walk(l.get("children") or [])
    walk(doc.get("layers") or [])
    n = 1
    while f"{base}{n}" in ids:
        n += 1
    return f"{base}{n}"


@action("titler.window", "Titler")
def titler_window(ctx):
    """Show the Titler, where titles are made as vector documents: text and shapes
    placed on the frame, styled, shadowed and outlined, drawn sharp at any size."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Titler")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.show_panel(PANEL)
    return h


def last_bin(sh):
    """The bin used last (else the first one open), or 0."""
    host = sh.widgets.get(sh.last_focused.get("bin")) or next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)
    return getattr(getattr(host, "instance", None), "bin", 0) if host is not None else 0


@action("titler.new", "New title (the Titler)")
def titler_new(ctx, name="", content=""):
    """A new title in the bin used last: one line of text, centered, drawn as vector by
    the engine; cut in at the record playhead (one undo step with making it) and edited
    there, or with no sequence in the record monitor put in the source monitor. Editing
    it later changes every place it is cut in."""
    made = ctx.engine.make_title(name, content=content, bin=last_bin(ctx.shell), cut_in=True)
    show_made(ctx, made["clip"], made["cut"])
    return made["clip"]


def show_made(ctx, clip, cut):
    """A new title shown to edit: on the record monitor where it was cut in (the Titler
    follows it there), else in the source monitor."""
    e = ctx.engine
    if not cut:
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
    h = titler_window(ctx)
    if h is not None and getattr(h, "instance", None) is not None:
        h.instance.edit(clip)
        if cut:
            h.instance.last_seen = h.instance.under_key = None  # the cut has changed: looked at again
            h.instance.follow_monitors()


@action("titler.from_preset", "New title from a preset")
def titler_from_preset(ctx, preset="", values=None, name=""):
    """A new title made from preset `preset` (the engine's: its fields filled from
    `values`, {field: value}) in the bin used last, named `name` (else the preset's
    title), cut in at the record playhead (else put in the source monitor) and opened in
    the Titler."""
    made = ctx.engine.make_title(name, preset=preset, values=values or {}, bin=last_bin(ctx.shell), cut_in=True)
    show_made(ctx, made["clip"], made["cut"])
    return {"clip": made["clip"]}


@action("titler.import_file", "Import title file")
def titler_import_file(ctx, path=""):
    """A title file (.ebtitle) brought into the project as a title clip in the bin used
    last (asked for if not given): it points at the file, so a title kept in this library
    is shared by every project that imports it."""
    if not path:
        from . import choosers as CH
        path = CH.file(ctx.shell, TX.tr("Import title file"), filters=TX.tr("Title files (*.ebtitle)"))
        if not path:
            return None
    sh = ctx.shell
    try:
        clip = ctx.engine.import_title_file(path, bin=last_bin(sh))["clip"]
    except Exception as e:  # noqa: BLE001  (not a title file: said)
        sh.say(TX.tr("Import title file: {problem}", problem=e))
        return None
    sh.say(TX.tr("Imported {file}", file=os.path.basename(path)))
    return {"clip": clip}


def dumps(doc):
    return json.dumps(doc, sort_keys=True)
