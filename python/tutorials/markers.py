"""Markers: a clip marker from the source and record monitors, a sequence marker, a
marker with its note typed in the Markers panel, going from one to the next
(docs/tutorials.md; help: panel/markers)."""

from . import Focus, Key, Load, Row, Run, SCENE16, SCENE16_CUT, Say, Seek, Type, Wait

ORDER = 11
TITLE = "Markers"
HELP = "panel/markers"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16
F = 1 / 24  # a frame, as a Seek's seconds

# The scene's three lines (cuts at frames 38 and 118, to 143), the timeline fitted to them.
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit")]

NEEDS = []

LINES = [
    Say("Markers note a moment, with a name and a note. Unlike marks, they're undo steps."),
    Say("F5 adds a marker at the active monitor's playhead. In the source monitor, it goes on the clip.",
        Load("Jacket CU 3"), Seek(1040 * F), Key("f5"), after=1.0),
    Say("A clip marker belongs to the clip: every item playing that part of it shows it, as a dot on its top edge.", Wait(0.5)),
    Say("On the record monitor, F5 marks the clip under the playhead, on the topmost selected track.",
        Focus("record"), Seek(20 * F), Key("f5"), after=1.0),
    Say("Shift F5 puts a sequence marker in the timeline's Markers lane, under the ruler. It keeps sync as the sequence is cut.",
        Seek(100 * F), Key("shift+f5"), after=1.0),
    Say("Control F5 adds a marker, and opens its note in the Markers panel, ready to type.",
        Seek(130 * F), Key("ctrl+f5"), after=0.8),
    Say("Type the note, and press Enter to keep it, as one undo step.", Type("Hold on his look", enter=True), after=1.0),
    Say("The panel lists the markers of what the active monitor shows, by time: color, timecode, track, name and note."),
    Say("Click a row to put the playhead on it. Enter, F2, or a double-click types in its name.",
        Row("markers", "00:00:04:04"), after=1.0),
    Say("F6 goes to the next marker, and Shift F6 to the one before.",
        Focus("record"), Seek(0), Key("f6"), Wait(0.6), Key("f6"), Wait(0.6), Key("f6"), Wait(0.6), Key("shift+f6")),
    Say("Delete removes the chosen marker. A clip marker goes from its clip, and so from every use of it.",
        Run("markers.remove"), after=1.0),
    Say("That's markers."),
]
