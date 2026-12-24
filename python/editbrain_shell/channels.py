"""How sound channels play, set by hand (Clip ▸ Channels, a clip's or a timeline item's
right-click ▸ Channels): mono, a stereo pair (left, right), 5.1 by order, or what the
file says. On the bin's chosen clips it sets their sound tracks A1, A2... in order; on
the timeline's chosen sound items, those items in track order (SetChannels)."""

from editbrain import text as TX

from .actions import action
from .colour import clips_here

LAYOUTS = [  # (layout, action, menu text)
    ("mono", "clip.channels_mono", TX.tr_later("Mono")),
    ("stereo", "clip.channels_stereo", TX.tr_later("Stereo pair (L, R)")),
    ("5.1", "clip.channels_51", TX.tr_later("5.1 by order")),
    ("auto", "clip.channels_auto", TX.tr_later("From the file")),
]
SETS = {  # how each command's help starts
    "mono": TX.tr_later("Channels: mono."),
    "stereo": TX.tr_later("Channels: stereo pair (l, r)."),
    "5.1": TX.tr_later("Channels: 5.1 by order."),
    "auto": TX.tr_later("Channels: from the file."),
}


def targets_here(ctx):
    """What to set: the timeline's chosen sound items when it has the focus, else the
    clips (the bin's chosen ones, or the source monitor's)."""
    sh = ctx.shell
    h = sh.widgets.get(sh.focused) if sh.focused else None
    inst = getattr(h, "instance", None)
    if h is not None and h.panel["kind"] == "timeline" and inst is not None:
        sound = {t["id"] for t in inst.tracks if t["kind"] == "Audio"}
        items = [it["id"] for t in inst.tracks if t["id"] in sound for it in t["items"] if it["id"] in inst.selected]
        if items:
            return items, "items"
    return clips_here(ctx), "clips"


def set_channels(ctx, layout, targets=None):
    targets, what = ([int(t) for t in targets], "") if targets else targets_here(ctx)
    got = ctx.engine.set_channels(targets, layout, label=f"channels {layout}")
    n = len(got)
    noun = what or ("clips" if "roles" in got[0] else "items")
    ctx.shell.say(f"{n} {noun[:-1] if n == 1 else noun}: channels {dict((l, t) for l, _, t in LAYOUTS)[layout]}")
    return got


def _make(layout, name, text):
    def run(ctx, targets=None):
        return set_channels(ctx, layout, targets)
    run.__doc__ = TX.sentences(SETS[layout], TX.tr_later(
        "On the chosen sound items in the timeline (in track order), else the "
        "bin's chosen clips' sound tracks A1, A2... in order, else the source monitor's clip "
        "(`targets`: clip or item ids). A stereo pair plays its left hard left and its right hard right; "
        "mono plays at its own and its track's pan; from the file is what its tags say. One undo step."))
    return action(name, lambda: TX.tr("Channels: {layout}", layout=TX.tr(text)))(run)


for _l, _n, _t in LAYOUTS:
    _make(_l, _n, _t)


def add_menu(menu, ctx, targets=None):
    """A Channels submenu on `menu` (a menus.Menu): each layout a command, with its key,
    set on `targets` (else what is chosen)."""
    sub = menu.sub(TX.tr("Channels"))
    for layout, name, text in LAYOUTS:
        if targets:
            sub.command(name, text, targets=targets)
        else:
            sub.command(name, text)
    return sub
