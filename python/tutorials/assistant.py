"""The Assistant: Claude inside editbrain, asked about the project and told what to do, its
edits as previews kept or dropped (help:
panel/assistant)."""

from . import Key, Load, PICTURE_ONLY, Say, Seek, Type, Wait, WaitFor

ORDER = 28.6
TITLE = "The Assistant"
HELP = "panel/assistant"
MEDIA = "bridge"
BIN = "Bridge scene"
SEQUENCE = {"name": "Bridge scene", "size": (1920, 1080), "rate": (24, 1)}
CUT = ["Thom CU", "Celia CU", "Thom CU 2", "Celia CU admit it"]
SETUP = [Load(CUT[0]), PICTURE_ONLY,  # picture only: no line heard cut off
         *(step for clip in CUT for step in (Load(clip), Seek(0), Key("i"), Seek(1.5), Key("o"), Key("v")))]
NEEDS = [
    "The user's Claude API key in the recording machine's keyring (the Assistant uses it; each run costs a little).",
    "The question is typed into the Assistant's box, assumed to have the focus when the panel opens (untried).",
    "Claude's answers differ each run: the lines say what happens in general, not what this answer says.",
    "Keep (one undo) is pressed with Enter on the timeline's preview bar, as the help says.",
]

LINES = [
    Say("The Assistant is Claude, inside editbrain. Ask it about your project, or tell it what to do. Control Alt A opens it.",
        Key("ctrl+alt+a"), Wait(1.0)),
    Say("It uses your own Claude key, kept in this machine's keyring, never in a file."),
    Say("Type in the box at the foot, and press Enter.",
        Type("Which clips are in this cut, and who speaks in each?", enter=True), WaitFor("assistant", say="Answered")),
    Say("It reads what it needs, the timeline, the bins, the transcripts, and the small chips under its answer say what it read."),
    Say("Ask it to change the cut.",
        Type("Make each shot half a second shorter at its end.", enter=True), WaitFor("assistant", say="A preview")),
    Say("An edit comes as a preview. The record monitor plays it and the timeline draws it, but nothing is kept yet.", Key("space"), Wait(4.0), Key("space")),
    Say("Keep it, as one undo, or drop it. Show each puts the record monitor at each place it changed, in turn.", Key("enter"), after=1.0),
    Say("Anything else that matters waits for you. A banner says what it wants to do, with Allow and Refuse, and only a click on Allow lets it."),
    Say("It never spends money unasked. A choice that costs comes as buttons, each with its cost."),
    Say("And if the production allows no AI, the Assistant isn't there at all."),
]
