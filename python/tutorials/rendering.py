"""Rendering: the Output panel, a preset, a render in the queue and into the Renders
bin, rendering again, a frame saved as a picture (docs/tutorials.md; help:
task/rendering)."""

from . import Focus, Key, Press, Row, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait, WaitFor, With

ORDER = 19
TITLE = "Rendering"
HELP = "task/rendering"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

# The scene's three lines cut together, to render (about 6 s).
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit")]

NEEDS = []

LINES = [
    Say("When the cut is ready, render it. Control M shows the Output panel over the bins.", Key("ctrl+m"), after=1.0),
    Say("It renders the record monitor's sequence: between its marks when both are set, else the whole."),
    Say("Choose a preset on the left: Masters for full quality, Uploads for each platform's size and bitrate, and Mine for your own.",
        Row("output", "H.264"), after=0.8),
    Say("Check the settings on the right: the size, how a frame of another shape is reframed, the file name and the folder."),
    Say("Then press Enter, or Render.", Run("output.render"), after=1.0),
    Say("The render joins the queue below. Background runs it at the lowest priority, and Take over at full speed.",
        WaitFor("renders", say="Once it's rendered")),
    Say("A finished render's clip goes into the project's Renders bin. Show opens its folder.", Wait(1.0)),
    Say("Control Shift M renders the sequence again as last time, without opening the panel. "
        "Save as my preset keeps the settings as a preset of your own."),
    Say("Control E saves the frame the active monitor shows as a picture, with no render.",
        Focus("record"), Seek(3.0), With(Key("ctrl+e"), Wait(1.5), Press("dialog", "Export")), after=1.0),
    Say("Its box asks the format, the folder and the size: PNG, TIFF or JPEG, and its own size or one you type."),
    Say("It's named after what it came from and its timecode, and runs in the Output panel's queue too.", Wait(1.0)),
    Say("Control Shift E saves every marker's frame, and the marked in and out, the same way."),
    Say("That's rendering."),
]
