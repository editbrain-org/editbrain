"""Transitions: a quick transition on a cut, its length, a dip to black from the
transition box, taking one off (docs/tutorials.md; help: task/transitions)."""

from . import Click, Focus, Key, Pick, Run, SCENE16, SCENE16_SHOTS, Say, Seek, Type, Wait

ORDER = 4
TITLE = "Transitions"
HELP = "task/transitions"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

# Three shots, picture only, each with a second or more of media past its marks (a two-second
# dissolve fits the first cut), the cuts at about 2.5 s and 5 s.
SETUP = [
    *SCENE16_SHOTS,
    Run("timeline.zoom_fit"),
    Run("transition.default_length", {"seconds": 1}),  # as shipped (the run before made it 2 s)
]

LINES = [
    Say("A transition goes on a cut. On picture, a dissolve, a dip to black or white, or a wipe. On sound, a dissolve."),
    Say("Park the record monitor's playhead near a cut.", Focus("record"), Seek(2.2)),
    Say("Press the backslash key for a quick transition. The default goes on the nearest cut, on every selected track.",
        Key("\\"), after=1.0),
    Say("The picture gets a dissolve of one second, centered on the cut. A sound track would get a dissolve of six frames."),
    Say("On the timeline, a transition is a band across its cut, with its kind's name on it. Play across it.",
        Seek(1.2), Key("space"), Wait(2.6), Key("space")),
    Say("Quick transition's length is in Sequence, Transitions. Make it two seconds.",
        Run("transition.default_length", {"seconds": 2})),
    Say("Press backslash again, and the dissolve on that cut is two seconds long.",
        Seek(2.2), Key("\\"), after=1.0),
    Say("Shift backslash opens the transition box at the nearest cut: its kind, its length, and where it sits on the cut.",
        Seek(5.2), Key("shift+\\"), after=1.0),
    Say("Choose Dip to black, and press Enter to apply it.", Pick("Dip to black"), Wait(0.4), Type("", enter=True), after=1.0),
    Say("Play it.", Seek(3.8), Key("space"), Wait(2.6), Key("space")),
    Say("To take a transition off, click its band and press Delete, or choose Remove in Sequence, Transitions.",
        Click("timeline", ("cut", "V1", 2, 0.85, 0)), Key("delete"), after=1.0),
    Say("Control Z puts it back.", Key("ctrl+z"), after=1.0),
    Say("That's transitions."),
]
