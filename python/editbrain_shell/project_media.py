"""The Project media tab's action and what the media commands ask of it (docs/projects-and-
media.md, Project media): Bin ▸ Project media opens it as a tab beside the bins, shown
only when asked; the panel is kinds/project_media.py. Its files and summary are the
engine's GetProjectMedia."""

from editbrain import text as TX
from .actions import action

PANEL = "project_media"


def tab(ctx):
    """The Project media tab a command was run from (its right-click or ⋯), else None."""
    panel = getattr(ctx, "panel", None) or {}
    if panel.get("kind") != PANEL:
        return None
    h = ctx.shell.widgets.get(panel.get("id"))
    return getattr(h, "instance", None)


def parts(ctx):
    """The parts of the library a library-wide command acts on: the tab's, else the open
    project's own (GetProjectMedia's summary). [part id]."""
    t = tab(ctx)
    summary = t.summary if t is not None else ctx.engine.project_media()["summary"]
    return [p["id"] for p in summary.get("parts") or []]


def library(ctx):
    """The library a library command acts on: the tab's, else the open project's own."""
    from .ingest_again import own_library
    t = tab(ctx)
    lib = (t.summary.get("library") if t is not None else None) or own_library(ctx.engine)
    if not lib:
        raise RuntimeError(TX.tr("this project has no library yet: ingest something first"))
    return lib


def refresh(shell):
    """The tab read again, if it is open (files moved, trashed, transcribed)."""
    h = shell.widgets.get(PANEL)
    if h is not None and getattr(h, "instance", None) is not None:
        h.instance.look = True
        h.instance.read()


@action("bin.project_media", "Project media")
def show(ctx):
    """The open project's media as a tab beside the bins: every file of its own library,
    then those of other libraries it uses, each with where this project uses it, its
    transcript and faces; dragged onto a bin, the chosen become clips there. Closed like
    a bin's tab; it shows again only when asked."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Project media")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.bring_forward(h)
    sh.show_panel(PANEL)
    return h
