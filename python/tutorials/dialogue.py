"""Dialogue: a line's fix planned (a word changed) in the Dialogue panel, and a temp
voice-over made in a built-in voice (docs/tutorials.md; help: panel/dialogue).

Scene 16: the cap's "No, I should go first.", planned as "No, I should ask first." The takes of the fix are not made: they would be spoken in the actor's own voice,
and the actor in these dailies hasn't been asked.
"""

from . import Fill, Focus, Key, Press, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait, WaitFor

ORDER = 29
TITLE = "Dialogue"
HELP = "panel/dialogue"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (transcribed already, in their library)
BIN = "Scene 16"
SEQUENCE = SCENE16

# The scene's three lines cut together.
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit")]

NEEDS = """The fix's takes are not made, so making them, hearing them and putting one in are
said, not shown: a take is the line spoken in the actor's own voice, and that needs the
actor's agreement, which nobody has asked for with this footage. With footage whose actor
has agreed: Tick("dialogue", "The actor agreed"), Press("dialogue", "Make 3 takes"),
WaitFor("dialogue"), Press("dialogue", "Put take 1 in").

The voice-over is made in the panel's first built-in voice (WaitFor("dialogue"))."""

LINES = [
    Say("The Dialogue panel speaks new words in an actor's own voice, and narration in any voice. Everything is made on "
        "this machine, and nothing is cut.", Run("window.dialogue"), after=0.8),
    Say("Stop the record monitor on a line. The panel shows the line's words.", Focus("record"), Seek(0.5), Wait(1.0), after=0.8),
    Say("Under Say instead, type it as it should be: a word changed, a word put in, or words added. Here, go becomes ask.",
        Fill("dialogue", "Say instead", "No, I should ask first."), after=1.2),
    Say("The panel says what it sees, and the words going are struck through."),
    Say("Voice is from the line's own take, by default. Tick The actor agreed, when they have: the fix records it. "
        "Here nobody has asked the actor, so no take is made."),
    Say("Make 3 takes, or Enter, makes them. Each take is the whole line spoken anew, heard back to check every word was said, "
        "and joined into the line."),
    Say("The new words go in during the quiet between words, at the loudness of the speech round them, with room tone "
        "from the take under them."),
    Say("Double-click a take to hear the fixed line. Put the take in lays it on the Synth track over the line, and keys "
        "the original silent under it. One undo step."),
    Say("For a temp voice-over, open the Voice-over tab, and type or paste a script.",
        Press("dialogue", "Voice-over"), Fill("dialogue", "Script", "This is a temp voice-over, in a built-in voice."), after=0.8),
    Say("Choose a voice, and Make the voice-over. It goes onto a VO track at the record playhead, a clip for each paragraph.",
        Focus("record"), Seek(0), Press("dialogue", "Make the voice-over"), WaitFor("dialogue", say="Once it's spoken"), after=0.8),
    Say("Synthetic speech in this sequence, under the tabs, lists every piece of it: what it says, its voice, and whether "
        "its speaker agreed."),
    Say("Play the scene from the start.", Focus("record"), Seek(0), Key("space"), Wait(6.0), Key("space"), after=0.5),
]
