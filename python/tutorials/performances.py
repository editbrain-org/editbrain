"""Finding performances: words marked in the cut (chosen in the Transcript panel), every
take that says them found, grouped by setup, to hear and cut in stacked
(docs/tutorials.md; help: panel/performances).

The footage is scene 16's twelve takes named by slate (MEDIA "takes": 16A the wide shot,
16B on the woman, 16C on the man in the cap, 16D on the man in the jacket), every one
saying the scene: see pages.py.
"""

from . import Focus, Key, Press, Row, Run, Say, Tick, Type, Wait, take

ORDER = 18
TITLE = "Finding performances"
HELP = "panel/performances"
MEDIA = "takes"  # The Cosmonaut, scene 16's dailies, named by slate (transcribed already)
BIN = "Scene 16"
SEQUENCE = {"name": "Scene 16", "size": (1920, 1080), "rate": (24000, 1001)}

# The scene's first three lines, from take 3 of the two close-ups.
SETUP = [*take("16C-3", 956, 993), *take("16D-3", 1009, 1088), *take("16C-3", 1074, 1098), Run("timeline.zoom_fit")]

NEEDS = """The words are chosen in the Transcript panel by its search ("she looked at me
first"), as the cut's take was heard.

Look in and Close readings too are pressed in the panel (each finds again, on a thread: a
Wait stands in, no WaitFor names it)."""

LINES = [
    Say("The Performances panel finds every take that says the words you marked in the cut, to hear them, and play the "
        "readings against each other."),
    Say("Mark in and out round the words in the record monitor. Or choose them in the Transcript panel, and Mark in and out.",
        Focus("record"), Run("window.transcript"), Focus("transcript"), Key("ctrl+f"), Type("she looked at me first"),
        Run("transcript.mark"), after=1.0),
    Say("Then right-click in the timeline, and Find performances of the marked words.",
        Run("performances.find_marked"), Wait(3.0), after=0.8),
    Say("The panel says the words between the marks, who says them, and the take they are cut from."),
    Say("Look in this setup, this scene, or the whole project. Takes are told apart by their slate names: sixteen D dash three "
        "is scene sixteen, setup sixteen D, take three.", Press("performances", "Setup 16D"), Wait(2.0),
        Press("performances", "Scene 16"), Wait(2.5), after=0.8),
    Say("Close readings too finds takes that say the words a little differently, their words in amber. Off, only "
        "readings said as written.", Tick("performances", "Close readings too", on=False), Wait(2.0),
        Tick("performances", "Close readings too", on=True), Wait(2.0), after=0.8),
    Say("Each reading is a row, grouped by setup, the best first. Click one to load that take in the source monitor, "
        "marked round its words.", Row("performances", "16D-1"), after=1.0),
    Say("Double-click it, or press the space bar, to hear it.", Row("performances", "16D-1", double=True), Wait(2.5)),
    Say("Tick the ones to cut in, and press Cut in, stacked. Each goes on tracks of its own above the cut, the best lowest, "
        "lined up with the words by its sound."),
    Say("The cut itself is untouched. Solo a track to hear its reading against the picture, or turn tracks off and on to compare."),
    Say("Undo takes the whole stack away, in one step."),
]
