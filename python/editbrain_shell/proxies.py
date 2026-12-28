"""Which proxies play, on this machine: Auto, proxies where made, a size forced (half,
quarter or eighth: where one isn't made the original shows and the monitor says "No
Proxy"), or originals. Play ▸ Proxies, a monitor's right-click, Settings ▸
Playback; keys can be given to each. Make missing proxies makes what a forced size lacks."""

from editbrain import text as TX

from .actions import action

# (action, mode, title)
MODES = [
    ("playback.proxies_auto", "auto", TX.tr_later("Auto")),
    ("playback.proxies_where_made", "proxies", TX.tr_later("Proxies where made")),
    ("playback.proxies_half", "half", TX.tr_later("Always half size")),
    ("playback.proxies_quarter", "quarter", TX.tr_later("Always quarter size")),
    ("playback.proxies_eighth", "eighth", TX.tr_later("Always eighth size")),
    ("playback.originals", "originals", TX.tr_later("Originals")),
]
ABOUT = {  # mode: its command's help
    "auto": TX.tr_later("Auto: the smallest proxy covering each layer on screen, originals once parked,\n"
                        "and proxies where originals would take more than this machine has. This machine's\n"
                        "choice, kept."),
    "proxies": TX.tr_later("Proxies wherever they're made (the smallest covering the layer, else the\n"
                           "biggest), parked too; the original where none is. This machine's choice, kept."),
    "originals": TX.tr_later("Originals always (an offline original still plays from its proxies). This\n"
                             "machine's choice, kept."),
    "half": TX.tr_later("Always the half-size proxy (LB), parked too. Where one isn't made the original\nshows and the monitor says \"No Proxy\"; Make missing proxies makes them. This machine's choice, kept."),
    "quarter": TX.tr_later("Always the quarter-size proxy (LB), parked too. Where one isn't made the original\nshows and the monitor says \"No Proxy\"; Make missing proxies makes them. This machine's choice, kept."),
    "eighth": TX.tr_later("Always the eighth-size proxy (LB), parked too. Where one isn't made the original\nshows and the monitor says \"No Proxy\"; Make missing proxies makes them. This machine's choice, kept."),
}
SAID = {"auto": TX.tr_later("Playing Auto"), "proxies": TX.tr_later("Playing proxies where made"),
        "half": TX.tr_later("Playing half-size proxies (where one isn't made, the original shows and the monitor says No Proxy; Make missing proxies makes them)"),
        "quarter": TX.tr_later("Playing quarter-size proxies (where one isn't made, the original shows and the monitor says No Proxy; Make missing proxies makes them)"),
        "eighth": TX.tr_later("Playing eighth-size proxies (where one isn't made, the original shows and the monitor says No Proxy; Make missing proxies makes them)"),
        "originals": TX.tr_later("Playing originals")}


def mode_of(status):
    """The mode as MODES names it ("half-lb" is "half")."""
    m = status.proxy
    if m in ("off", "originals"):
        return "originals"
    return m.removesuffix("-lb")


def _set(mode, title):
    def run(ctx):
        ctx.engine.set_proxy(mode=mode, save_as_default=True)
        ctx.shell.say(TX.tr(SAID[mode]))
        return mode
    run.__doc__ = ABOUT[mode]
    return run


for name, mode, title in MODES:
    action(name, title)(_set(mode, title))


@action("playback.make_missing_proxies", "Make missing proxies")
def make_missing(ctx, sequence=None, bin=None):
    """Make every proxy the record monitor's sequence (or `sequence`, or `bin`'s clips)
    is missing, at the size forced (else half), in the background, the frames under the
    playhead first; it pauses while the picture moves."""
    e = ctx.engine
    if sequence is None and bin is None:
        sequence = e.status().sequence or None
    if not sequence and not bin:
        raise RuntimeError(TX.tr("no sequence on the record monitor: load one, or right-click a bin"))
    e.make_proxies(sequence=int(sequence or 0), bin=int(bin or 0), missing=True)
    ctx.shell.say(TX.tr("Making the missing proxies (the jobs at the right of the status bar show them coming)"))


def menu(ctx, m):
    """The Proxies submenu (a monitor's right-click, Play ▸ Proxies)."""
    try:
        now = mode_of(ctx.engine.status())
    except Exception:  # noqa: BLE001
        now = None
    sub = m.sub(TX.tr("Proxies"))
    for name, mode, title in MODES:
        sub.command(name, title, checked=now == mode)
    sub.sep()
    sub.command("playback.make_missing_proxies")
    return sub


def not_made_note(status):
    """What the monitor's layers lack, said once as it changes: "" when nothing."""
    missing = sorted({(l.not_made_file, l.proxy_not_made) for l in status.layers if l.proxy_not_made})
    if not missing:
        return ""
    f, spec = missing[0]
    if len(missing) > 1:
        return TX.tr("No proxy: {file} and {more} more ({size}), showing the original. Right-click the monitor ▸ Proxies ▸ Make missing proxies",
                     file=f, more=len(missing) - 1, size=spec.split("-")[0])
    return TX.tr("No proxy: {file} ({size}), showing the original. Right-click the monitor ▸ Proxies ▸ Make missing proxies", file=f, size=spec.split("-")[0])
