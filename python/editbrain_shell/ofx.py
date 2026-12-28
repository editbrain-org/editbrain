"""OpenFX picture effects in the shell (docs/ofx.md): the commands behind the
Inspector's OpenFX section (kinds/ofx_section.py). The plugins on this machine are the
engine's to find (ScanOfx) and an item's effects its to keep (SetOfx); a plugin's effect
is in every render, and shows in playback once its item is rendered."""

from editbrain import text as TX
from .actions import action


def _item(ctx):
    from . import inspector as I
    ch = I.chosen(ctx.shell)
    if not ch or ch.get("clip") or len(ch["items"]) != 1:
        raise RuntimeError(TX.tr("Choose one picture clip (in the timeline, or park the record monitor on it)"))
    return ch["items"][0]


def _section(ctx):
    """The Inspector's OpenFX section, opened if it is folded (None: no Inspector)."""
    from . import inspector as I
    p = I.panel(ctx.shell)
    if p is None:
        return None
    f = p.folds.get("ofx")
    if f is not None and f.applies and not f.is_open():
        f.set_open(True)
    return getattr(p, "ofx_section", None)


def _follow(ctx):
    from . import inspector as I
    p = I.panel(ctx.shell)
    if p is not None:
        p.refresh()


@action("ofx.scan", "Scan for OpenFX plugins")
def scan(ctx, all=False, folders=None):
    """Look through the OpenFX plugin folders for plugins: OFX_PLUGIN_PATH's, the
    system's standard folder and your own (`folders`, whole paths, replaces those set;
    Settings holds them). Each plugin file is tried in a process of its own, so one that
    crashes is listed as failed and skipped. `all`: try every file again, not only new
    and changed ones. It runs in the background."""
    r = ctx.engine.scan_ofx(all=bool(all), folders=folders)
    ctx.shell.say(TX.tr("Scanning for OpenFX plugins…") if r.get("started") else TX.tr("A scan for OpenFX plugins is running already"))
    s = _section(ctx)
    if s is not None:
        s.plugins = {}
    return r


@action("ofx.add", "Add an OpenFX effect…")
def add(ctx, plugin=None):
    """Add an OpenFX effect to the chosen picture clip, after those it has: `plugin`, a
    plugin's identifier (as the engine's GetOfx lists them), or with none the Inspector's
    list of the plugins on this machine. It is applied to the clip's finished picture,
    after its correction, effects, mask and Transform. One undo step."""
    item = _item(ctx)
    from . import inspector as I
    I.show_panel(ctx)
    s = _section(ctx)
    if plugin is None:
        if s is None:
            raise RuntimeError(TX.tr("The Inspector is not open"))
        s.show_item([item])
        s.choose()
        return None
    fx = ctx.engine.ofx(item)["effects"]
    effects = [{"plugin": e["plugin"], "values": e.get("set") or {}, "off": bool(e.get("off"))} for e in fx] + [{"plugin": plugin}]
    r = ctx.engine.set_ofx(item, effects, label=TX.tr("Add an OpenFX effect"))
    _follow(ctx)
    return r


@action("ofx.remove", "Remove the clip's OpenFX effects")
def remove(ctx, effect=0):
    """Take an OpenFX effect off the chosen picture clip: `effect`, which, counted from
    1; 0 for all of them. One undo step."""
    item = _item(ctx)
    fx = ctx.engine.ofx(item)["effects"]
    effects = [{"plugin": e["plugin"], "values": e.get("set") or {}, "off": bool(e.get("off"))} for e in fx]
    n = int(effect)
    if n:
        if not 1 <= n <= len(effects):
            raise RuntimeError(TX.trn("The clip has {n} OpenFX effect", "The clip has {n} OpenFX effects", len(effects)))
        del effects[n - 1]
    else:
        effects = []
    r = ctx.engine.set_ofx(item, effects, label=TX.tr("Remove OpenFX effects") if not n else TX.tr("Remove an OpenFX effect"))
    _follow(ctx)
    return r


@action("ofx.render", "Render the clip's OpenFX effects")
def render(ctx):
    """Render the chosen picture clip with its OpenFX effects now, so playback shows them:
    a plugin works too slowly to run while playing. The clip alone is rendered (an item
    render); where an effect takes a second picture, which is what lies under the clip,
    the timeline is rendered over the clip instead. Exports and timeline renders have
    the effects whether or not this is done."""
    item = _item(ctx)
    seq = ctx.shell.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("The clip's sequence is not in the record monitor"))
    info = ctx.engine.ofx(item)
    if any(e.get("second") and not e.get("off") for e in info["effects"]):
        r = ctx.engine.render_timeline(seq, info["from"], info["to"])
        ctx.shell.say(TX.trn("Rendering the clip with what is under it: {n} part queued", "Rendering the clip with what is under it: {n} parts queued", r["queued"]) if r["queued"] else TX.tr("The clip is rendered already"))
        return r
    r = ctx.engine.render_items(seq, [item])
    ctx.shell.say(TX.trn("Rendering the clip: {n} part queued", "Rendering the clip: {n} parts queued", r["queued"]) if r["queued"] else TX.tr("The clip is rendered already"))
    return r
