"""Basic edits: load a take, play it, mark a whole line and splice it into a sequence,
three times, so the cut is an exchange between the two men; play the cut
(docs/tutorials.md; help: task/cutting). Overwrite, lift and extract are their own
tutorial (overwrite_lift_extract), made from this cut.

The clips are scene 16's dailies, whole takes. The lines are take 3's, in the two
close-ups (frames of each take, at 23.976): the man in the cap, 956-993 ("No, I should go
first. I'm the oldest."); the man in the jacket, 1009-1088 ("Oh no, you're not playing
that card again. Besides, she looked at me first."); the cap again, 1074-1098 ("You're
out of your mind."). Each mark falls in the quiet between two lines, so the cut is the
same every time it is made: 38, 80 and 25 frames, 143 in all.
"""

from . import Focus, Hold, Key, Load, SCENE16, Say, Seek, Wait

ORDER = 1
TITLE = "Basic edits"
HELP = "task/cutting"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

LINES = [
    Say("This is editbrain. In this tutorial you'll cut three lines of a scene together."),
    Say("The bin holds the scene's takes. Double-click one to load it into the source monitor, on the left.",
        Load("Cap CU 3")),
    Say("Play it with L.", Hold("l", 3.5)),
    Say("J plays backwards, and K stops.", Hold("j", 1.2)),
    Say("A take runs from before the slate to after the cut. His first line is forty seconds in. "
        "Go to just before it, and press I to mark in.", Seek(956 / 24), Key("i")),
    Say("Play to the end of the line, and press O to mark out.", Hold("l", 1.6), Seek(993 / 24), Key("o")),
    Say("Press V to splice the marked part into the sequence, at the record monitor's playhead.", Key("v"), after=1.2),
    Say("The other man answers. Load his close-up.", Load("Jacket CU 3")),
    Say("Mark it the same way: in just before he speaks, out just after he stops.",
        Seek(1009 / 24), Key("i"), Hold("l", 3.4), Seek(1088 / 24), Key("o")),
    Say("And splice it in. Each splice goes in at the playhead, which waits at the end of the last.",
        Key("v"), after=1.2),
    Say("Once more, for the reply, from the first take again.", Load("Cap CU 3"),
        Seek(1074 / 24), Key("i"), Hold("l", 1.1), Seek(1098 / 24), Key("o"), Key("v"), after=1.2),
    Say("Every edit can be undone with Control Z, and done again with Control Shift Z.",
        Key("ctrl+z"), Wait(0.8), Key("ctrl+shift+z"), after=1.0),
    Say("Click the record monitor, go to the start, and play the cut with the space bar.",
        Focus("record"), Seek(0), Key("space"), Wait(6.4), Key("space"), after=0.5),
    Say("That's your first cut. Next: overwrite, lift and extract."),
]
