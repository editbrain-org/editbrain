"""Multicam: synced angles made into a multicam group, a cut of it, the multicam grid,
switching angles while stopped (docs/tutorials.md; help: panel/sync, and the monitor's
multicam grid in panel/monitor).

The footage is sync.py's: take 3 of scene 16's second setup, two cameras and the sound
recorder (see sync.py's docstring).
"""

from . import Choose, Engine, Focus, Key, Press, Run, Say, Seek, Wait

ORDER = 26.3
TITLE = "Multicam"
HELP = "panel/sync"
MEDIA = "shoot"  # The Cosmonaut, scene 16, setup 2, take 3: two cameras and the recorder
BIN = "Take 3"
SEQUENCE = {"name": "Multicam", "size": (1920, 1080), "rate": (24000, 1001)}

FRAME = 29_429_400  # flicks a frame at 23.976
FROM, LENGTH = 911 * FRAME, 575 * FRAME  # the scene in the group: from 38 s in (the slate and the wait before it left out), 24 s long

# The Sync panel open on every clip, checked and given devices and roles (sync.py shows
# those two steps).
SETUP = [Choose("Camera A", "Camera B", "Recorder"), Run("sync.clips"), Press("sync", "1 · Check the clips"), Wait(2.0), Press("sync", "2 · Apply devices and roles"), Wait(2.0)]

NEEDS = """The Sync panel's steps run on threads: Sync by sound gets Wait(8) and Make the
group Wait(2). The panel names the cameras' group "Event 1" (the copied project already has an "Event").

Cutting the group into the sequence is done with the engine's edit_source, as sync_check
does: 24 s of the group from where the scene starts.

The grid's number keys are run as multicam.switch, and Shift and a number as
multicam.switch_marked: the grid takes them before the keymap, and the check knows no
"1" to "9" keys (no panel kind binds them)."""

LINES = [
    Say("A multicam group is made from clips synced on one clock: here, two cameras and a sound recorder of one take, "
        "in the Sync panel."),
    Say("Sync by sound puts every clip on the clock.", Press("sync", "3 · Sync by sound"), Wait(8.0), after=1.0),
    Say("Make the group clusters the synced clips into multicam groups, one for each stretch of shooting.",
        Press("sync", "4 · Make the group"), Wait(2.0), after=1.0),
    Say("Cut the group into a sequence, as you would a clip.",
        Engine("edit_source", {"kind": "overwrite", "sequence": "@Multicam", "media": "@Event 1", "tracks": ["V1", "A1"],
                               "source_in": FROM, "dur": LENGTH, "at": 0}, "Overwrite the group into Multicam"),
        Focus("record"), Seek(0), after=1.0),
    Say("Then Sequence, Multicam, Multicam grid. Every camera shows in its own tile on the source monitor, playing in "
        "step with the cut, the one the cut is on outlined.", Run("multicam.grid"), after=1.5),
    Say("Stopped, a tile's number switches the piece under the playhead to that camera. Here, two.",
        Seek(4.0), Run("multicam.switch", {"key": 2}), after=1.5),
    Say("With Control, it cuts there first. One, from here on.",
        Seek(8.0), Run("multicam.switch", {"key": 1, "cut": True}), after=1.5),
    Say("Down and Up preview the next or previous camera with something under the piece. Enter keeps it.",
        Key("arrowdown"), Wait(1.0), Key("enter"), after=1.2),
    Say("Shift and a number switches every piece between the record monitor's marks to that camera.",
        Seek(14.0), Key("i"), Seek(18.0), Key("o"), Run("multicam.switch_marked", {"key": 2}), after=1.5),
    Say("Play the cut from the start.", Seek(0), Key("space"), Wait(8.0), Key("space"), after=0.5),
    Say("That's a multicam cut. Cutting one live, as it plays, is the next tutorial."),
]
