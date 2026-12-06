"""Overwrite, lift and extract, on the cut Basic edits makes: a phrase taken out of a line
with Z (a gap) and, undone, with X (closed up); the woman's reaction overwritten with B,
picture only (the source's sound boxes off), over the jump that leaves, so his words run
on under her (docs/tutorials.md; help: task/cutting).

The cut (SETUP, as Basic edits makes it): the cap 0-37, the jacket 38-117, the cap's reply
118-142. In the jacket's line, frames 1020-1062 of his take ("you're not playing that card
again, besides,") come out in the quiet either side: "Oh no. She looked at me first." In
the sequence that is frames 49-91. The jump is then at frame 49; the woman listening
(frames 1158-1177 of her second take) goes over frames 44-63.
"""

from . import Focus, Key, Load, SCENE16, SCENE16_CUT, Say, Seek, Track, Wait

ORDER = 1.2
TITLE = "Overwrite, lift and extract"
HELP = "task/cutting"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

SETUP = [*SCENE16_CUT]

LINES = [
    Say("In this tutorial you'll take a phrase out of a line, and cover the cut with a reaction."),
    Say("Here's the second man's line.", Focus("record"), Seek(38 / 24), Key("space"), Wait(3.5), Key("space")),
    Say("Say we want to lose 'you're not playing that card again'. Mark in on the record monitor where it starts, and out where it ends.",
        Seek(49 / 24), Key("i"), Seek(91 / 24), Key("o")),
    Say("Z lifts it out, and leaves a gap. Nothing after it moves.", Key("z"), after=1.2),
    Say("A gap plays as black and silence. Undo it with Control Z.", Key("ctrl+z"), after=1.0),
    Say("X extracts it instead. The gap closes, and everything after moves up.", Key("x"), after=1.2),
    Say("Play over the cut.", Seek(38 / 24), Key("space"), Wait(2.6), Key("space")),
    Say("His words join up, but his picture jumps. A shot of the woman listening can cover it."),
    Say("Load her take, and mark the part to use.", Load("Woman 2"), Seek(1158 / 24), Key("i"), Seek(1177 / 24), Key("o")),
    Say("We want her picture, not her sound. In the timeline, click the source A1 and A2 boxes, so only V1 goes in.",
        Track("A1", source=True), Track("A2", source=True)),
    Say("On the record monitor, G clears the marks. Park the playhead just before the jump.",
        Focus("record"), Key("g"), Seek(44 / 24)),
    Say("B overwrites. The clip goes over what's there, at the playhead, and nothing after it moves.",
        Focus("source"), Key("b"), after=1.2),
    Say("Turn the source sound boxes back on for the next edit.", Track("A1", source=True), Track("A2", source=True)),
    Say("Play it. His line runs on under her, and the jump is gone.",
        Focus("record"), Seek(0), Key("space"), Wait(4.4), Key("space"), after=0.5),
    Say("That's overwrite, lift and extract."),
]
