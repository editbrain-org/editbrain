"""Match Frame and Reverse Match Frame, as Avid has them, and Find bin: each asked of the
engine (MatchFrame, ReverseMatchFrame, GetPlaying), which finds what plays at the
playhead as a clip and its time.

Match Frame (Shift+F): the clip under the active monitor's playhead, on the topmost
selected track, loaded into the source monitor at the frame that plays there, marked
in at it (its out kept, unless before it); a multicam's item, the clip of the angle it
plays. From the source monitor on a subclip: the clip it came from,
at the same frame. Reverse Match Frame (Alt+Shift+F): the source monitor's frame found in
the record monitor's sequence, on the selected tracks; the record playhead goes to the
next place it plays after the playhead (round to the first), so pressing again goes on
to the next."""

from editbrain import text as TX
from .actions import action


@action("editbrain.match_frame", "Match frame")
def match_frame(ctx):
    """Load the clip under the active monitor's playhead into the source monitor, at the
    frame that plays there, marked in at it (its out kept, unless before it): from a sequence, the clip on the topmost
    selected track (picture first, then sound from A1); from the source monitor on a
    subclip, the clip it was made from."""
    ctx.engine.match_frame()


@action("editbrain.reverse_match_frame", "Reverse match frame")
def reverse_match_frame(ctx):
    """Find the source monitor's frame in the record monitor's sequence, on the selected
    tracks, and put the record playhead there: the next place it plays after the playhead
    (round to the first), so again goes on to the next. A subclip's frame is found
    wherever its clip plays it."""
    ctx.engine.reverse_match_frame()


@action("editbrain.find_bin", "Find the clip's bin")
def find_bin(ctx, clip=0):
    """Open the bin that holds the clip under the active monitor's playhead and choose the
    clip there, scrolled into view (Avid's Find Bin):
    from a sequence, the clip on the topmost selected track (picture first, then sound
    from A1), as it was cut in (a subclip or a group as the bin has it; one in no bin,
    the clip it came from); from the source monitor, the clip loaded there. `clip`: that
    clip (the one right-clicked in a timeline). Gives the clip found and its bin."""
    from . import actions as A
    got = ctx.engine.playing(clip=int(clip or 0))
    if not got["clip"]:
        raise RuntimeError(TX.tr("no clip under the playhead on the selected tracks"))
    show = A.ACTIONS.get("bin.show")
    if show is None:
        raise RuntimeError(TX.tr("the bins are not open"))
    for held in got["in"]:
        if not held["bins"]:
            continue
        shown = show.fn(ctx, ids=[held["clip"]])
        if shown:
            ctx.shell.say(TX.tr("{clip} is in {bin}", clip=held['name'] or TX.tr("the clip"), bin=held['bins'][0]['name'] or TX.tr("its bin")))
            return {"clip": held["clip"], "bin": shown[held["clip"]]}
    raise RuntimeError(TX.tr("that clip is in no bin"))


@action("editbrain.match_frame_by_monitor", "Match frame by monitor")
def match_frame_by_monitor(ctx):
    """The monitor buttons' match frame: Match frame with the record monitor active,
    Reverse match frame with the source monitor active; its button shows which."""
    (reverse_match_frame if ctx.monitor().monitor == 2 else match_frame)(ctx)
