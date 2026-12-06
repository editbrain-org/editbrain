"""Captions: cues made from the transcript of a cut, read in the Captions panel, kept to
a broadcast standard (another chosen, then Conform), played, exported as SRT
(docs/tutorials.md; help: panel/captions)."""

import os

from . import Focus, Key, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait

ORDER = 17
TITLE = "Captions"
HELP = "panel/captions"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (transcribed already, in their library)
BIN = "Scene 16"
SEQUENCE = SCENE16

# Where the SRT is written (a file: a "~/" "path" argument would be made as a folder).
SRT = os.path.join(os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials"), "Scene 16.srt")

# The scene's three lines cut together.
SETUP = [*SCENE16_CUT, Run("timeline.zoom_fit"), Focus("record"), Seek(0)]

NEEDS = """Make captions and Export captions are run with their answers (ask=False)
instead of their dialogs: the lines say what the dialogs ask. The SRT goes to
~/editbrain-tutorials/Scene 16.srt."""

LINES = [
    Say("Captions are made from the transcript of what is cut in. This cut's clips have been transcribed."),
    Say("Sequence, Captions, Make captions. It asks the range, the track, its language and purpose, and the broadcast "
        "standard to keep to.",
        Run("captions.make", {"range": "whole", "standard": "us_broadcast", "speaker": "dash", "break_at_cuts": True, "ask": False}),
        after=1.5),
    Say("The cues are kept to the standard, on a caption track above the picture."),
    Say("The Captions panel shows each cue: its in over its out, how long it is on screen, its characters a second, "
        "and its text."),
    Say("Play it, and the record monitor shows the captions as they come.",
        Focus("record"), Seek(0), Key("space"), Wait(3.5), Key("space"), after=0.6),
    Say("A track keeps one standard. Choose another from the panel's more menu: here, UK broadcast.",
        Run("captions.standard", {"standard": "uk_broadcast"}), after=1.2),
    Say("Choosing a standard changes nothing until Conform, but the warnings follow it at once. A duration or speed in "
        "the warn color breaks it."),
    Say("Conform keeps the track to its standard as far as it can, without losing a word. Lines are broken again, "
        "short cues held longer, and ends put on shot changes.",
        Run("captions.conform"), after=1.5),
    Say("What still breaks it is listed in the banner: shorten the cue, or give it more time."),
    Say("Double-click a cue, or press Enter, to type into it."),
    Say("Export captions writes SRT, WebVTT, SCC, TTML or SBV. It says first whether the track keeps to its standard.",
        Run("captions.export", {"format": "srt", "path": SRT, "ask": False}), after=1.2),
    Say("A render leaves captions out, unless the Output panel's Captions says Burn in, or Beside it."),
]
