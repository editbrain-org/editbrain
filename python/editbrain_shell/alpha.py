"""How a shot's own transparency (its alpha element, kept beside its picture at ingest)
is read: Clip ▸ Alpha, and the clip's right-click menu in the bin and the timeline."""

from editbrain import text as TX

from .actions import action
from .colour import clips_here

READS = {"straight": TX.tr_later("Straight"), "premultiplied": TX.tr_later("Premultiplied"), "ignore": TX.tr_later("Ignored")}


def with_alpha(ctx, clips):
    """Those of `clips` that have an alpha element; none: an error saying so."""
    have = [r["id"] for r in ctx.engine.clips(clips) if r.get("alpha")]
    if not have:
        raise RuntimeError(TX.tr("no alpha element: the chosen clips' pictures are solid"))
    return have


def say(ctx, clips, info):
    n = len(clips)
    read = TX.tr(READS[info["alpha_read"]]).lower()
    ctx.shell.say(TX.trn("{n} clip: alpha {read}, inverted", "{n} clips: alpha {read}, inverted", n, read=read) if info["alpha_invert"]
                  else TX.trn("{n} clip: alpha {read}", "{n} clips: alpha {read}", n, read=read))
    return info


def _read(read):
    def run(ctx, clips=None):
        clips = with_alpha(ctx, [int(c) for c in clips] if clips else clips_here(ctx))
        return say(ctx, clips, ctx.engine.set_clip_alpha(clips, read=read))
    run.__doc__ = {
        "straight": TX.tr_later("Read the chosen clips' alpha elements as straight (`clips`, else the bin's chosen\nclips, the timeline's chosen items' clips or the source monitor's clip). One undo step."),
        "premultiplied": TX.tr_later("Read the chosen clips' alpha elements as premultiplied (`clips`, else the bin's chosen\nclips, the timeline's chosen items' clips or the source monitor's clip). One undo step."),
        "ignore": TX.tr_later("Read the chosen clips' alpha elements as ignore (`clips`, else the bin's chosen\nclips, the timeline's chosen items' clips or the source monitor's clip). One undo step."),
    }[read]
    return run


action("clip.alpha_straight", "Straight alpha")(_read("straight"))  # not text: a command's title, in the catalog as it is declared
action("clip.alpha_premultiplied", "Premultiplied alpha")(_read("premultiplied"))  # not text: as above
action("clip.alpha_ignore", "Ignore alpha")(_read("ignore"))  # not text: as above


@action("clip.alpha_invert", "Invert alpha")
def invert(ctx, clips=None):
    """Invert the chosen clips' alpha elements, or put them back (`clips` as for Straight
    alpha): the first clip's way decides. One undo step."""
    e = ctx.engine
    clips = with_alpha(ctx, [int(c) for c in clips] if clips else clips_here(ctx))
    now = e.clips(clips[:1])[0]["alpha_invert"]
    return say(ctx, clips, e.set_clip_alpha(clips, invert=not now))


def add_menu(m, rows):
    """An Alpha submenu on menu `m` for clip `rows` (GetClips rows); none with an alpha
    element: no submenu."""
    have = [r for r in rows if r.get("alpha")]
    if not have:
        return
    clips = [r["id"] for r in have]
    read = have[0].get("alpha_read")
    a = m.sub(TX.tr("Alpha"), help="task/alpha")
    a.command("clip.alpha_straight", checked=read == "straight", clips=clips)
    a.command("clip.alpha_premultiplied", checked=read == "premultiplied", clips=clips)
    a.command("clip.alpha_ignore", checked=read == "ignore", clips=clips)
    a.sep()
    a.command("clip.alpha_invert", checked=bool(have[0].get("alpha_invert")), clips=clips)
