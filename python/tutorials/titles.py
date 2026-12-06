"""Titles: Ctrl+T over the cut, typing, moving and sizing, the Title panel, the guides and a
delivery matte (docs/tutorials.md; help: task/titles)."""

from . import Context, Drag, Focus, Key, Press, Run, SCENE16, SCENE16_CUT, Say, Seek, Tick, Type, Wait

ORDER = 7
TITLE = "Titles"
HELP = "task/titles"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

# A cut to put the title over: the scene's three lines.
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit")]

NEEDS = []

LINES = [
    Say("In this tutorial you'll put a title over your cut."),
    Say("A title is text the engine draws over the tracks below it. Cut in, it's a clip like any other."),
    Say("Park the record monitor where the title should start.", Focus("record"), Seek(0.5)),
    Say("Press Control T. The title is made in the bin, and cut in for five seconds, on the track above the picture.",
        Key("ctrl+t"), after=1.0),
    Say("Its text is chosen, so just type to replace it. Then press Enter.", Type("Who asks her first?", enter=True), after=1.0),
    Say("To move it, drag inside its frame.", Drag("title", "inside", (0.5, 0.84)), after=0.6),
    Say("Drag a corner's handle to scale it, or just outside a corner to turn it.", Drag("title", "corner", (0.70, 0.91)), after=1.0),
    Say("The rest of the look, its font, colors and outline, is in the Title panel. Here, bold, with an outline.",
        Run("title.window"), Press("title", "B"), Tick("title", "Outline"), after=1.0),
    Say("Done stops editing, as Escape on the monitor does.", Run("title.done")),
    Say("Play it, and the title is drawn over the picture.", Focus("record"), Seek(0), Key("space"), Wait(4.0), Key("space")),
    Say("Right-click a monitor's picture for its Guides menu: the safe areas, a center cross, and the frame of another aspect.",
        Context("record", (0.45, 0.35), ("Guides", "Center cross")), after=1.2),
    Say("Control Shift G turns them off, and back on. Guides are drawn over the monitor only, never into a render.",
        Key("ctrl+shift+g"), Wait(0.8), Key("ctrl+shift+g")),
    Say("For a master that carries its bars, choose Sequence, Delivery matte, and an aspect. Here, a square one, for a social post.",
        Run("sequence.matte", {"aspect": "1:1"}), after=1.5),
    Say("The bars go over the whole sequence, on a track of their own. Unlike the guides, they're part of the picture, and render."),
    Say("Choosing None takes the matte off.", Run("sequence.matte", {"aspect": ""}), after=1.0),
    Say("That's titles. For layers, rolls and presets, there's the Titler."),
]
