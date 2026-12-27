"""Stabilization in the shell (docs/compositing-audio-spec.md, step 9, its lean scope):
Analyze a picture item (a "stabilize" pass over its
clip's frames, which the engine finds from the item, with frames either side where the
clip has them so the smoothing has room at its cuts), turn it on or off (before and after), Smooth or Lock.
The settings themselves are the Inspector's Stabilize section (kinds/stabilize_section.py)."""

from editbrain import text as TX
from .actions import action


def running(e, item):
    """The stabilize pass running for item `item`'s track, or None."""
    st = e.stabilize(item)
    track = ((st.get("settings") or {}).get("track")) or 0
    return next((p for p in e.passes() if p["kind"] == "stabilize" and p["track"] == track and track and p["state"] in ("running", "held")), None)


def analyse(sh, item, model=None):
    """A stabilize pass started over item `item`'s frames (its track again, if it has
    one), the item set to use its track: the engine finds the clip, its file and the
    frames (StartPass with the item). Returns the pass's id."""
    return sh.engine.start_pass("stabilize", item=item, range="item", params={"model": model} if model else None)


def _item(ctx):
    from . import inspector as I
    ch = I.chosen(ctx.shell)
    if not ch or ch.get("clip") or len(ch["items"]) != 1:
        raise RuntimeError(TX.tr("Choose one picture item to stabilize (in the timeline, or park the record monitor on it)"))
    return ch["items"][0]


def follow(sh):
    """The Inspector's Stabilize section and the timeline shown as they are."""
    for h in sh.widgets.values():
        if h.instance is None:
            continue
        if h.panel["kind"] == "inspector":
            ss = getattr(h.instance, "stabilize_section", None)
            if ss is not None:
                ss.refresh()
        if h.panel["kind"] == "timeline":
            h.instance.canvas.update()


@action("stabilize.analyse", "Analyze to stabilize")
def analyse_action(ctx):
    """Find how the camera moved over the chosen picture item (in the background, waiting
    while you play), and steady it: Smooth, over 30 frames, cropped to hide the edges.
    Again: analyzed afresh (after a trim that wants more of the clip, say)."""
    analyse(ctx.shell, _item(ctx))
    follow(ctx.shell)


@action("stabilize.toggle", "Stabilize on or off")
def toggle(ctx):
    """The chosen item stabilized, or shown as it was (before and after); its analysis is
    kept either way."""
    item = _item(ctx)
    s = ctx.engine.stabilize(item).get("settings")
    if not s:
        raise RuntimeError(TX.tr("Not analyzed: Analyze to stabilize first"))
    ctx.engine.set_stabilize(item, label=TX.tr("Stabilize off") if s["on"] else TX.tr("Stabilize on"), on=not s["on"])
    follow(ctx.shell)


@action("stabilize.lock", "Lock the shot (or smooth it)")
def lock(ctx):
    """Locked: the shot held still, as if on a tripod (it zooms in more); else Smooth:
    the camera's own move kept, the shake taken out."""
    item = _item(ctx)
    s = ctx.engine.stabilize(item).get("settings")
    if not s:
        raise RuntimeError(TX.tr("Not analyzed: Analyze to stabilize first"))
    to = "smooth" if s["mode"] == "lock" else "lock"
    ctx.engine.set_stabilize(item, label=TX.tr("Lock the shot") if to == "lock" else TX.tr("Smooth the shot"), mode=to)
    follow(ctx.shell)


@action("stabilize.off", "Take stabilizing off")
def off(ctx):
    """The chosen item's stabilization taken off (its analysis, a track, stays on the clip
    for the Tracking panel)."""
    ctx.engine.stabilize_off(_item(ctx))
    follow(ctx.shell)
