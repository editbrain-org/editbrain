"""The Titler: a title from a preset cut in over the cut, its fields and layers, played;
then a credit roll at the end (docs/tutorials.md; help: panel/titler)."""

from . import Drag, Fill, Focus, Key, Press, Row, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait

ORDER = 8
TITLE = "The Titler"
HELP = "panel/titler"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

# A cut to put the titles over: the scene's three lines.
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit")]

NEEDS = []

LINES = [
    Say("In this tutorial you'll make a title in the Titler, from a preset, and then a credit roll."),
    Say("Open the Titler from the tool strip, or Window, Panels, Titler.", Run("titler.window"), after=1.0),
    Say("Its Presets tab is a library of ready-made titles: lower thirds, cards, rolls and crawls, and fun ones."),
    Say("Park the record monitor where the title should go.", Focus("record"), Seek(0.5)),
    Say("Double-click a preset's tile to cut it in at the record playhead. Here, a name and role on a bar.",
        Row("titler", "Name and role on a bar", double=True), after=1.0),
    Say("Its preset fields come first in the Edit tab: the words, a color, and how many frames it takes to come in.",
        Fill("titler", "Name", "Scene 16", enter=True), Fill("titler", "Role", "Take 3", enter=True), after=0.8),
    Say("Its layers and all their settings are folded under them: text, shapes and pictures, the top one last.",
        Press("titler", "Layers and all settings ▸"), after=1.0),
    Say("On the monitor, click a layer to choose it, and drag it to move it. Every place the title is cut in shows the change.",
        Focus("record"), Seek(2.0), Drag("record", (0.33, 0.85), (0.37, 0.79)), after=1.0),
    Say("Play it. The bar grows in from the left, and the name follows.",
        Focus("record"), Seek(0.25), Key("space"), Wait(3.5), Key("space")),
    Say("A roll goes at the end. Press End to go there.", Focus("record"), Key("end")),
    Say("End credits, two columns, is a roll. Its credits are lines: a role, a bar, then a name, and a hash for a heading.",
        Press("titler", "Presets"), Row("titler", "End credits, two columns", double=True), after=1.0),
    Say("It rises from below the frame until it has all gone, a whole number of pixels every frame, so it never judders.",
        # Play by its command: the credits box has the keys after the roll is made.
        Focus("record"), Run("editbrain.play_stop"), Wait(7.0), Run("editbrain.play_stop")),
    Say("Cut in, a roll plays like any other title. Its frames are drawn as they play, so a long roll takes no room."),
    Say("That's the Titler."),
]
