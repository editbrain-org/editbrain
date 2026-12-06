"""Playing and marking: J K L and their speeds, stepping, the start and the end, marks
and going to them, the edits, typing a timecode, match frame (docs/tutorials.md; help:
task/playing-and-marking)."""

from . import Focus, Hold, Key, Load, SCENE16, SCENE16_CUT, Say, Seek, Type, Wait

ORDER = 2
TITLE = "Playing and marking"
HELP = "task/playing-and-marking"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

# The three whole lines cut together to play and match from (cuts at frames 38 and 118),
# and the wide shot loaded in the source monitor, where its action starts.
SETUP = [
    *SCENE16_CUT,
    Load("Wide 2"), Seek(2400 / 24),
]

LINES = [
    Say("In this tutorial you'll play clips, step through them, and mark them."),
    Say("The keys act on the active monitor, the one whose bar is lit. Click a monitor to make it active.",
        Focus("source")),
    Say("L plays forward. Press it again to play faster, and again for faster still.",
        Key("l"), Wait(0.8), Key("l"), Wait(0.5), Key("l"), Wait(0.1), Key("k")),
    Say("K stops. J plays backward, and faster each time too.", Hold("j", 1.5)),
    Say("The arrow keys step a frame back or forward. Hold one down to keep stepping.",
        Key("arrowleft"), Key("arrowleft"), Key("arrowleft"), Key("arrowright"), Key("arrowright")),
    Say("The space bar plays, or stops.", Key("space"), Wait(1.5), Key("space")),
    Say("Home goes to the start. End goes to the end, just past the last frame.",
        Key("home"), Wait(0.6), Key("end")),
    Say("To mark, press I for the in, at the frame shown.", Seek(2420 / 24), Key("i")),
    Say("And O for the out. The out goes after the frame shown, so that frame is in.", Seek(2480 / 24), Key("o")),
    Say("Q goes to the in, and W to the out.", Key("q"), Wait(0.6), Key("w")),
    Say("Marks belong to the clip, not the monitor. Load another clip, then the first again, and its marks are where you left them.",
        Load("Jacket CU 3"), Wait(0.8), Load("Wide 2"), after=1.2),
    Say("D clears the in, and F the out.", Key("d"), Wait(0.6), Key("f"), after=0.8),
    Say("Mark again, and G clears both at once.", Seek(2420 / 24), Key("i"), Seek(2480 / 24), Key("o"), Wait(0.6), Key("g"), after=1.0),
    Say("In the record monitor, S goes to the next edit, and A to the edit before.",
        Focus("record"), Seek(0), Key("s"), Wait(0.6), Key("s"), Wait(0.6), Key("a")),
    Say("To go to a timecode, type it on the number pad, and press Enter. A plus goes that far on from here.",
        Key("numplus", "Type a timecode"), Type("100", enter=True), after=1.0),
    Say("Shift F is match frame. The clip under the record playhead loads into the source monitor, at that frame, marked in.",
        Key("shift+f"), after=1.2),
    Say("Alt Shift F is reverse match frame. The record playhead goes to where the source monitor's frame plays in the sequence.",
        Focus("source"), Key("arrowright"), Key("arrowright"), Key("alt+shift+f"), after=1.2),
    Say("That's playing and marking."),
]
