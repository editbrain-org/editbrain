"""Another edit system: a cut sent as OTIO, EDL and AAF, and an EDL brought in as a new
sequence (docs/tutorials.md; help: panel/interchange)."""

import os

from . import Focus, Key, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait

ORDER = 23
TITLE = "Another edit system"
HELP = "panel/interchange"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

HOME = os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials")
OUT = os.path.join(HOME, "projects")  # made by the runner before the run
OTIO, EDL, AAF = (os.path.join(OUT, f"Scene 16.{x}") for x in ("otio", "edl", "aaf"))

# A short cut to send: the scene's three lines, each whole.
SETUP = [
    *SCENE16_CUT,
]
NEEDS = [
    "Send and Bring in are run as their commands, interchange.export and interchange.import, with the file named "
    "(the panel's Choose… is a file chooser the runner can't fill); the panel's What happened list doesn't fill from "
    "them, the status line says what was sent.",
    "The files are written to ~/editbrain-tutorials/projects, over those of the last run.",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll send a cut to another edit system, and bring one in."),
    Say("For finishing elsewhere, color, an online, or a cut started on another system, use the Interchange panel. "
        "It's in File, Export, To another edit system.",
        Run("window.interchange"), after=1.2),
    Say("The record monitor's sequence is chosen to start. Then choose the format: what the other system reads. "
        "The line under it says who reads it and what it carries."),
    Say("OTIO, OpenTimelineIO, carries every track, cuts and dissolves, markers, and each clip's file and timecode.",
        Run("interchange.export", {"path": OTIO, "format": "otio"}), after=1.0),
    Say("An EDL is for any edit system, color suite or online. A list carries one picture track, with up to four sound tracks.",
        Run("interchange.export", {"path": EDL, "format": "edl"}), after=1.0),
    Say("FCP 7 XML carries every track, linked picture and sound, and each sound clip's level and pan."),
    Say("AAF, for Pro Tools and Media Composer, is the one to send to a sound mixer. The sound goes inside it, "
        "each clip's part of its file with handles either side, so the mixer can open it without your files.",
        Run("interchange.export", {"path": AAF, "format": "aaf", "sound": "embed", "handles": 2}), after=1.0),
    Say("To bring a cut in, choose its file: an OTIO, an EDL, an XML or an AAF. A list doesn't say its frame rate, so say it."),
    Say("Bring in makes a new sequence, one undo step, and opens it in the record monitor.",
        Run("interchange.import", {"path": EDL, "rate": [24000, 1001], "name": "Scene 16, from the EDL"}), after=1.0),
    Say("Each clip in the file is found among the project's clips: by its file, its name, or its reel.",
        Focus("record"), Seek(0), Key("space"), Wait(5.5), Key("space")),
    Say("A clip found nowhere is left out, with a red marker where it was. Ingest its file, and bring the cut in again."),
    Say("That's a cut sent to another system, and one brought in."),
]
