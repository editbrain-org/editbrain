"""Alpha: a shot with its own transparency (a lower third, ProRes 4444) cut in over another,
and how its alpha is read (docs/tutorials.md; help: task/alpha)."""

import os

from . import Choose, Focus, Key, Load, Pick, Press, Run, SCENE16, Say, Seek, Wait, WaitFor, With, take

ORDER = 25
TITLE = "Alpha"
HELP = "task/alpha"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

FLICKS = 705_600_000  # a second
HOME = os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials")
ALPHA = os.path.join(HOME, "media", "alpha")  # Lower third.mov: ProRes 4444 with a soft-edged alpha, 5 s, made with ffmpeg
MAKES = ["Lower third"]  # a clip the run brings in

# The lower third ingested into the bin, the wide shot on V1, and an empty V2 above it.
SETUP = [
    With(Run("bin.ingest", {"paths": [ALPHA]}), Pick("tutorials"), Press("dialog", "OK")), WaitFor("ingest"), Run("shell.show_bins"),
    *take("Wide 2", 2420, 2540),
    Run("timeline.new_video_track"),
]
NEEDS = [
    "Footage: ~/editbrain-tutorials/media/alpha holding Lower third.mov, a ProRes 4444 lower third with a soft-edged "
    "alpha, 1920x1080, 5 s, no sound (made with ffmpeg: a bar and a name on a clear frame, faded in and out).",
    "The lower third is dropped on V2 with Cut in from the source, dropped (editbrain.source_drop, at half a second, "
    "track @track:V2), as dragging the source picture onto the timeline does: the drag itself isn't drawn.",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll lay a shot with its own transparency over another."),
    Say("A shot can carry its own transparency, an alpha channel: ProRes 4444 from a graphics package, say, or QuickTime Animation."),
    Say("Ingest keeps it as an alpha element. Its picture is made DNxHR like any other, and its alpha goes beside it "
        "in a separate lossless file, so soft edges stay soft."),
    Say("In frame view, a clip with an alpha element has a small checkerboard in its corner.", Run("bin.show_frames"), after=1.5),
    Say("In list view, the Alpha column says how it is read. Right-click the column titles to show it.", Run("bin.show_list"), after=1.0),
    Say("Nothing else about the shot changes. It's one clip, cut in like any other.",
        Load("Lower third"), Seek(0.0), Key("i"), Seek(4.5), Key("o")),
    Say("Drag it from the source monitor onto the track above the shot, and its transparency comes with it.",
        Run("editbrain.source_drop", {"at": FLICKS // 2, "kind": "overwrite", "track": "@track:V2"}), after=1.0),
    Say("Play it, and the shot shows through.", Focus("record"), Seek(0.0), Key("space"), Wait(5.0), Key("space"), Seek(2.5), Focus("bin")),
    Say("To say how a clip's alpha is read, choose it in a bin and use Bin, Clip, Alpha. Most files are straight alpha, so that's the default."),
    Say("Premultiplied is for colors already multiplied by the alpha. Choose it if a shot shows a dark fringe round its edges.",
        Choose("Lower third"), Run("clip.alpha_premultiplied"), after=1.5),
    Say("Ignore alpha shows the picture solid, the alpha left aside.", Run("clip.alpha_ignore"), after=1.5),
    Say("Invert alpha shows what was clear, and clears what showed.", Run("clip.alpha_straight"), Run("clip.alpha_invert"), after=1.5),
    Say("Each is one undo step. Straight alpha, and it's as it was.", Run("clip.alpha_invert"), Run("clip.alpha_straight"), after=1.0),
    Say("That's a shot with its own transparency."),
]
