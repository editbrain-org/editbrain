"""Shared projects: several people in one project at once, each bin and sequence changed
only by whoever holds it (help:
task/shared-projects). Sam, on another machine, is a second engine of the runner's
(Other steps)."""

from . import Key, Load, OpenBin, Other, Run, SCENE16, Say, Wait

ORDER = 21.5
TITLE = "Shared projects"
HELP = "task/shared-projects"
MEDIA = "scene16"
BIN = "Scene 16"
SEQUENCE = SCENE16
SAM = ["Cap CU 1", "Jacket CU 1", "Wide 1"]
SETUP = [
    Load("Wide 2"),  # a picture in the source monitor from the start
    Other("open"),
    Other("bin", "Sam's selects", SAM),
    Other("sequence", "Sam's cut", SAM),
]
NEEDS = [
    "Sam is a second engine on this machine with settings of its own (machine edit-2): untried until the first recording.",
    "Hovering a red bin for who has it isn't shown (no pointer moves yet).",
]

LINES = [
    Say("Anyone can open a project, on any number of machines at once. Here, Sam has this one open on another machine."),
    Say("Each bin and each sequence is changed only by whoever holds it. Green is yours. Red is someone else's."),
    Say("Hold the mouse over a red one to see who has it, on which machine, and since when.", Wait(1.0)),
    Say("Opening a bin holds it. Sam's selects is Sam's, so it opens read only. You can still play, mark and cut from its clips.",
        OpenBin("Sam's selects"), Wait(1.0)),
    Say("To change it, ask Sam for it.", Run("sharing.ask"), after=1.0),
    Say("Sam sees your ask, with Give it and Keep it. When Sam gives it, it turns green: it's yours now.",
        Other("give"), Wait(1.5)),
    Say("A sequence is held while it's in the record monitor. One someone else has opens in the source monitor instead, to cut from.",
        Load("Sam's cut"), Wait(1.0)),
    Say("To change it, duplicate it into a bin of yours. The copy is yours to cut.",
        Run("sharing.duplicate_mine", {"oid": "@Sam's cut", "name": "Sam's cut, my version", "into": "@bin:Scene 16"}), after=1.5),
    Say("Everyone sees everyone else's changes about every half second while stopped, never while playing."),
    Say("Undo takes back only your own steps.", Key("ctrl+z"), after=0.8),
    Say("If a machine crashes, its bins come free after two minutes, and Take over gives them to you."),
    Say("On a NAS or other shared storage it all works the same. editbrain notices shared storage by itself, "
        "and keeps a copy of what it reads on this machine, so bins open fast."),
]
