"""Live editing: a multicam cut as it plays, a tile's number pressed to cut there and
switch, the pass kept as a take when it stops, another dropped (docs/tutorials.md; help:
panel/sync, and the monitor's multicam grid in panel/monitor).

The footage is sync.py's: take 3 of scene 16's second setup, two cameras and the sound
recorder (see sync.py's docstring). SETUP makes the group and its cut as multicam.py does
on screen.
"""

from . import Choose, Engine, Focus, Key, Press, Run, Say, Seek, Wait

ORDER = 26.6
TITLE = "Live editing"
HELP = "panel/sync"
MEDIA = "shoot"  # The Cosmonaut, scene 16, setup 2, take 3: two cameras and the recorder
BIN = "Take 3"
SEQUENCE = {"name": "Multicam", "size": (1920, 1080), "rate": (24000, 1001)}

FRAME = 29_429_400  # flicks a frame at 23.976
FROM, LENGTH = 911 * FRAME, 575 * FRAME  # the scene in the group: from 38 s in (the slate and the wait before it left out), 24 s long

# Synced, grouped, the group cut in whole, the grid open on the source monitor.
SETUP = [Choose("Camera A", "Camera B", "Recorder"), Run("sync.clips"), Press("sync", "1 · Check the clips"), Wait(2.0), Press("sync", "2 · Apply devices and roles"), Wait(2.0),
         Press("sync", "3 · Sync by sound"), Wait(8.0), Press("sync", "4 · Make the group"), Wait(2.0),
         Engine("edit_source", {"kind": "overwrite", "sequence": "@Multicam", "media": "@Event 1", "tracks": ["V1", "A1"],
                                "source_in": FROM, "dur": LENGTH, "at": 0}, "Overwrite the group into Multicam"),
         Focus("record"), Seek(0), Run("multicam.grid")]

NEEDS = """SETUP presses the Sync panel's four steps, then cuts the cameras' group ("Event 1") in
with the engine's edit_source (see multicam.py's NEEDS).

The grid's number keys are run as multicam.switch, as a press while playing does: the
grid takes them before the keymap, and the check knows no "1" to "9" keys. Takes… and
Live pass latency… are dialogs: said, not opened."""

LINES = [
    Say("With a cut of a multicam group in the record monitor and the multicam grid open, you can cut it live, as it plays."),
    Say("Play the cut. Press a tile's number to cut there and switch to that camera. The first one starts a live pass by itself.",
        Key("space"), Wait(2.0), Run("multicam.switch", {"key": 2}), Wait(3.0), after=0.0),
    Say("Keep going, as the scene asks.",
        Run("multicam.switch", {"key": 1}), Wait(3.0), Run("multicam.switch", {"key": 2}), Wait(2.5),
        Run("multicam.switch", {"key": 1}), Wait(3.0), after=0.0),
    Say("Stop, and the whole pass is kept as a take, in one undo step.", Key("space"), after=1.2),
    Say("In the timeline, each piece shows its camera's number and name, in the camera's color."),
    Say("Play it back from the start.", Seek(0), Key("space"), Wait(10.0), Key("space"), after=0.5),
    Say("Try another pass. Escape drops it instead, and the cut is as it was.",
        Seek(0), Key("space"), Wait(1.5), Run("multicam.switch", {"key": 2}), Wait(2.5), Key("escape", caption="Drop the live pass"), after=1.2),
    Say("Takes, on the bar across the top, lists the passes kept: lay one down again over its range or the marks, "
        "or compare two."),
    Say("If your presses land late, Live pass latency has you tap along to a flash and a beep. Live switches are moved "
        "back by that much."),
    Say("Stopped, a number switches the piece under the playhead instead, so a live cut is easy to touch up."),
]
