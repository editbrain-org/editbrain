"""Color: the Color panel's wheels on one use of a clip, Bypass to compare, the correction
copied to the clip's other uses, and the Color layout (docs/tutorials.md; help:
task/colour)."""

from . import Drag, Focus, Key, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait

ORDER = 9
TITLE = "Color"
HELP = "task/colour"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

# The scene's three lines: the cap's close-up, the jacket's, the cap's again (cuts at
# frames 38 and 118), so the cap's close-up is used twice, for Copy to other uses.
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit")]

NEEDS = []


def wheel(name, x, y):
    """A wheel's puck dragged from its middle, by parts of the wheel."""
    return Drag("panel:colour", ("#Wheel", name, 0.5, 0.5), ("#Wheel", name, 0.5 + x, 0.5 + y))


def slider(which, by):
    """A slider dragged from its middle by a part of its length: one of the named ones by
    its label ("Temperature"), a wheel's brightness by its number (0 is Lift's)."""
    at = ("#Slider", which) if isinstance(which, int) else (which,)
    return Drag("panel:colour", (*at, 0.5, 0.5), (*at, 0.5 + by, 0.5))


LINES = [
    Say("In this tutorial you'll correct the color of a shot, and give the clip's other uses the same."),
    Say("Control Shift C is the Color layout: the Color panel and the scopes beside the record monitor.",
        Key("ctrl+shift+c"), Wait(1.5)),
    Say("It corrects the picture under the record monitor's playhead. Here, the close-up of the man in the cap.",
        Focus("record"), Seek(0.5), after=1.0),
    Say("At the top, This use: the correction belongs to this one use of the clip."),
    Say("Lift, gamma and gain are wheels for the shadows, the middle and the highlights. Offset moves all of it alike."),
    Say("Drag a wheel's puck towards a color to push that part of the picture towards it. The slider under it is its brightness.",
        wheel("gain", -0.04, -0.05), slider(0, -0.1), after=1.0),
    Say("Temperature makes it warmer or cooler. Every drag is one undo step, and works while playing.",
        slider("Temperature", 0.12), after=1.2),
    Say("The scopes measure the corrected picture, so you can see what each drag did."),
    Say("Bypass shows the picture without the correction, to compare.", Run("colour.bypass"), Wait(1.2), Run("colour.bypass"), after=1.0),
    Say("This close-up is used again later in the cut. Copy to other uses gives every other use the same.",
        Run("colour.copy_to_uses"), after=1.0),
    Say("Go there, and it's corrected too.", Focus("record"), Seek(5.4), after=1.2),
    Say("Corrections come after each clip is brought to the sequence's color, so they work alike whatever the camera."),
    Say("Press Control Shift C again to go back to the layout you were in.", Key("ctrl+shift+c"), after=1.0),
    Say("That's color."),
]
