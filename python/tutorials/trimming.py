"""Trimming: a cut chosen with U and rolled from the keys, a frame and ten frames at a
time, each an undo step; taking sides with P, ] and [; trimming by playing (L, K) and
the loop (Space); Alt+U; Trim shows; the mouse's ripple, roll, overwrite trim and slip,
and the tools for them (docs/tutorials.md; help: task/trimming)."""

from . import Click, Drag, Focus, Key, Run, SCENE16, SCENE16_SHOTS, Say, Seek, Wait

ORDER = 3
TITLE = "Trimming"
HELP = "task/trimming"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

# Three shots with media to spare at their ends (the first cut, at about 2.5 s, rolls ten
# frames either way), the timeline fitted to them.
SETUP = [
    *SCENE16_SHOTS,
    Run("timeline.zoom_fit"),
]

LINES = [
    Say("Trimming changes where a cut falls. In this tutorial you'll trim from the keys, then with the mouse."),
    Say("Park the record playhead near a cut.", Focus("record"), Seek(2.2)),
    Say("Click the timeline, and press U. It chooses the cut nearest the playhead, on the selected tracks, as a roll: one side gets longer as the other gets shorter.",
        Focus("timeline"), Key("u"), after=1.0),
    Say("The full stop key trims a frame later, and the comma key a frame earlier. The record monitor loops round the cut as you trim.",
        Key("."), Wait(0.5), Key("."), Wait(0.5), Key(",")),
    Say("The slash key trims ten frames later, and M ten frames earlier.",
        Key("/"), Wait(1.0), Key("m"), after=1.0),
    Say("Each press is its own undo step. Control Z takes the last one back.", Key("ctrl+z"), after=1.2),
    Say("Escape lets go, and stops the loop.", Key("escape")),
    Say("Press U again, then P. Every chosen cut takes the end before it, ready for a ripple.",
        Focus("timeline"), Key("u"), Wait(0.5), Key("p"), after=1.0),
    Say("The close bracket takes the start after it instead, and the open bracket both sides again, a roll.",
        Key("]"), Wait(0.8), Key("[")),
    Say("With a cut chosen, L plays its side on, and K stops and trims it by how far it played, as one undo step.",
        Key("p"), Key("l"), Wait(0.6), Key("k"), after=1.0),
    Say("Space loops round the cut, and Space again stops it.", Key("space"), Wait(1.5), Key("space")),
    Say("Let go, and Alt U brings the last cuts you trimmed back, on their sides.",
        Key("escape"), Wait(0.5), Key("alt+u"), after=1.0),
    Say("Shift U changes what the monitors show while you trim: both sides of the cut, the side you are trimming, or neither.",
        Key("shift+u"), Wait(0.4), Key("shift+u"), Wait(0.4), Key("shift+u")),
    Say("Control Z takes the trim by playing back.", Key("ctrl+z"), Key("escape")),
    Say("With the mouse, point at a cut. Drag one side for a ripple: that piece gets longer or shorter, and what follows moves to suit.",
        Drag("timeline", ("cut", "V1", 1, 0.5, -5), ("cut", "V1", 1, 0.5, -75), seconds=1.1), after=1.0),
    Say("Drag the point itself for a roll.", Key("escape"),
        Drag("timeline", ("cut", "V1", 2, 0.5, 0), ("cut", "V1", 2, 0.5, 60), seconds=1.1), after=0.8),
    Say("Shift drag for an overwrite trim: only that piece changes.", Key("escape"),
        Drag("timeline", ("cut", "V1", 2, 0.5, 5), ("cut", "V1", 2, 0.5, 65), mods="shift", seconds=1.1), after=0.8),
    Say("Control Shift drag an item to slip it. It stays in place, and shows an earlier or later part of its source.",
        Key("escape"), Drag("timeline", ("item", "V1", 1, 0.5), ("item", "V1", 1, 0.5, 80), mods="ctrl+shift", seconds=1.1), after=0.8),
    Say("With items chosen instead of a cut, the same keys slide them; the open bracket switches them to a slip.",
        Click("timeline", ("item", "V1", 1, 0.5)), Key("."), Wait(0.5), Key("."), Wait(0.5), Key("["), Wait(0.5), Key(","), Key("escape")),
    Say("Play the cut to see the trims.", Focus("record"), Seek(0), Key("space"), Wait(4.0), Key("space")),
    Say("That's trimming."),
]
