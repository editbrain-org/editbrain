"""Cutting by transcript: a clip's words read in the Transcript panel, words chosen and
added to the edit list, a sequence made from it, a word taken out of the cut by its text
(docs/tutorials.md; help: panel/transcript).

The words searched for are scene 16's, as take 3 was heard: the cap's "No, I should go
first. I'm the oldest." (Cap CU 3), the jacket's "you're not playing that card again,
besides, she looked at me first" (Jacket CU 3) and "let's toss a coin" (Cap CU 3); then
"besides" deleted from the cut.
"""

from . import Focus, Key, Load, Run, Say, Seek, Type, Wait

ORDER = 16
TITLE = "Cutting by transcript"
HELP = "panel/transcript"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (transcribed already, in their library)
BIN = "Scene 16"
SEQUENCE = None  # Make sequence makes it
F = 1 / 24  # a frame, as a Seek's seconds

NEEDS = """The dailies come transcribed (the transcripts are in their library), so
Transcribe is said, not run: Transcription shows it.

If a phrase isn't found as typed, the search says "not found" and Add to edit list adds the
clip's marks instead. Clicking and dragging over words needs the words' places in the
panel: the search box chooses them here."""

LINES = [
    Say("The Transcript panel shows what is said as text, where its words are found, marked, and gathered into a cut."),
    Say("First, the clips are transcribed: choose them on the Media tab of the Projects window, and press Transcribe. "
        "These have been already."),
    Say("Open the Transcript panel from the tool strip, or Window, Panels, Transcript.", Run("window.transcript"), after=0.8),
    Say("Load a clip, and the panel shows its words. The word the monitor plays is underlined as it plays.",
        Load("Cap CU 3"), Seek(950 * F), Key("space"), Wait(3.5), Key("space"), after=0.8),
    Say("Click a word to choose it, or drag over several. Or find them: Control F, and type.",
        Focus("transcript"), Key("ctrl+f"), Type("No, I should go first. I'm the oldest."), after=1.2),
    Say("Add to edit list puts the chosen words in the Edit list, with their in and out.", Run("editlist.add"), after=1.2),
    Say("Load the next clip, choose its line, and add it.",
        Load("Jacket CU 3"), Focus("transcript"), Key("ctrl+f"),
        Type("you're not playing that card again, besides, she looked at me first."), Run("editlist.add"), after=1.2),
    Say("And a third.",
        Load("Cap CU 3"), Focus("transcript"), Key("ctrl+f"), Type("let's toss a coin."), Run("editlist.add"), after=1.2),
    Say("Each end is padded by a few frames, so no word is clipped. Make sequence puts every row end to end, in a new sequence.",
        Run("editlist.make_sequence", {"name": "Who asks first"}), after=1.0),
    Say("With the record monitor active, the panel shows the sequence's words, in cut order.",
        Focus("record"), Seek(0), Key("space"), Wait(7.0), Key("space"), after=0.6),
    Say("Choose words here, and Delete takes them out of the sequence and closes up. Here, besides.",
        Focus("transcript"), Key("ctrl+f"), Type("besides,"), Run("transcript.delete"), after=1.2),
    Say("Control Z puts them back, if you change your mind. Play it again from the start.",
        Focus("record"), Seek(0), Key("space"), Wait(6.5), Key("space"), after=0.5),
    Say("That's a cut made by its words."),
]
