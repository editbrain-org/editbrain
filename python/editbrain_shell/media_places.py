"""Media locations a library names that this machine does not know.

A library keeps media used where it lies as a location's name and the rest of the path
(docs/engine.md, Media locations), and each machine says where that location is. The
engine finds one by itself where it can (a share mounted under that name, or a folder
of that name beside a location it has). One it cannot find is named in
Status.unknown_locations: its media is offline, a notice at the menu bar's right says
so, and Clip ▸ Media ▸ Say where media is… asks for its folder, once. The location is
made read-only: media kept by something else is played where it lies and never written
beside."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from .actions import action


def unknown(sh):
    try:
        return list(sh.engine.status().unknown_locations)
    except Exception:  # noqa: BLE001  (the engine gone)
        return []


def follow(sh, status):
    """The notice kept true to the engine's status."""
    names = list(status.unknown_locations)
    if names == getattr(sh, "unknown_locations", []):
        return
    sh.unknown_locations = names
    for w in getattr(sh, "windows", []):
        bar = w.menuBar() if hasattr(w, "menuBar") else None
        if bar is None or getattr(sh, "default_view", None) is not None:
            continue  # the default interface's own notice has the corner
        if not names:
            if getattr(sh, "places_notice", None) is not None:
                bar.setCornerWidget(None, QtCore.Qt.Corner.TopRightCorner)
                sh.places_notice = None
            continue
        from . import controls as C
        box = C.Banner(C.ShellCtx(sh), TX.tr("Media not found on this machine"), "in " + ", ".join(names), tone="warn",
                       buttons=[(TX.tr("Say where…"), "media.say_where", "primary", False)])
        bar.setCornerWidget(box, QtCore.Qt.Corner.TopRightCorner)
        box.show()
        sh.places_notice = box
        break


@action("media.say_where", "Say where media is…")
def say_where(ctx, places=None):
    """For each media location a library names that this machine does not know, say
    which folder it is here (`places`: {name: folder}; none asks for each). Each is made
    a read-only media location, and its clips come online. Once one is said, others of
    the same server are found beside it without asking."""
    e = ctx.engine
    names = unknown(ctx.shell)
    if not names:
        ctx.shell.say(TX.tr("Every media location this project names is known here"))
        return []
    said = []
    for name in names:
        if name not in unknown(ctx.shell):
            continue  # found beside one just said
        folder = (places or {}).get(name)
        if folder is None and places is None:
            from . import choosers as CH
            folder = CH.folder(ctx, TX.tr("Where is {name} on this machine? Choose the folder that is {name}", name=name), "/mnt", over=QtWidgets.QApplication.activeWindow())
        if not folder:
            continue
        e.set_media_location(name, folder, read_only=True)
        said.append(name)
    left = unknown(ctx.shell)
    ctx.shell.say(TX.trn("{n} media location set", "{n} media locations set", len(said)) + ("; " + TX.tr("still not known: {names}", names=', '.join(left)) if left else ""))
    return said
