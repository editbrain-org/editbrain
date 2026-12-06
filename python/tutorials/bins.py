"""Bins: folders and bins, a bin as a list or as frames, sorting, the bin map, colors and
notes (help: panel/bins, panel/bin)."""

from . import Choose, Click, Context, Drag, Fill, Focus, Key, OpenBin, Row, Run, Say, Type, Wait

ORDER = 1.5
TITLE = "Bins"
HELP = "panel/bin"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = None
SETUP = [Drag("divider", ("bin", 0), ("bin", 260)), Drag("divider", ("bins", 0), ("bins", 170))]  # the Bins panel and the bin wide enough for their names, Find a bin and a few frames across
NEEDS = [
    "A new bin's name is typed where it opens to type (assumed to have the focus).",
]

LINES = [
    Say("Bins hold your clips and sequences. The Bins panel, top left, has the project's folders and bins."),
    Say("Control N makes a bin, its name open to type.", Focus("bins"), Key("ctrl+n"), Type("Selects", enter=True), after=0.8),
    Say("Control Shift B makes a folder. Drag bins onto a folder to put them in it.",
        Key("ctrl+shift+b"), Type("Scene 17", enter=True), Drag("panel:bins", "Selects", "Scene 17", real=True),
        Row("bins", "Scene 17", double=True), after=0.8),
    Say("Double-click a bin to open it, as a tab beside the Bins panel.", OpenBin("Scene 16"), after=0.8),
    Say("A bin shows its clips as a list, a row each, with columns you choose.", Run("bin.show_list"), Wait(1.0)),
    Say("Or as frames: a picture of each clip, placed freely, to arrange as you like.", Run("bin.show_frames"), Wait(1.5)),
    Say("Sort and Arrange, in the bin's header, put the frames in order.",
        Focus("bin"), Key("ctrl+a"), Run("bin.sort_frames", {"by": "name"}), Wait(0.6), Run("bin.arrange_grid"), after=1.0),
    Say("Alt M shows the bin map: the whole bin in small, to get around a big one.", Key("alt+m"), Wait(1.5), Key("alt+m")),
    Say("Choose a clip and press Control Alt N to add a note to it.",
        Choose("Cap CU 3"), Key("ctrl+alt+n"), Type("Best take", enter=True), after=0.8),
    Say("Its right-click gives it a color.", Context("bin", "Cap CU 3", ("Color", "Red")), after=1.0),
    Say("Each clip lives in one bin. Copying it into another bin makes a separate clip of the same media."),
    Say("Find a bin, in the Bins panel's header, shows only the bins whose names hold what you type.",
        Fill("bins", "Find a bin", "sel"), Wait(1.2), Fill("bins", "Find a bin", "")),
    Say("Close all bins puts every open bin away at once. Each opens again just as you left it.",
        Run("bins.close_all"), Wait(0.8), OpenBin("Scene 16")),
    Say("And a bin is read only when it's opened, so even a feature's project opens fast."),
]
