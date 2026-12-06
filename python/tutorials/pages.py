"""Script pages: the script loaded, a scene's page on the Page, its takes lined up against
its lines (as written or said differently), a take opened over the page from the source
monitor, the setups hidden, combined or open (docs/tutorials.md; help: panel/pages).

The footage is scene 16's twelve takes named by slate (MEDIA "takes": 16A the wide shot,
four takes; 16B on the woman, two; 16C on the man in the cap, three; 16D on the man in
the jacket, three), every one saying the scene, and a page of script for it written from
what the takes say (~/editbrain-tutorials/footage/script/Scene 16.fountain: seven
speeches, CAP and JACKET for the two men). Shared with performances.py.
"""

import os

from . import Choose, Drag, Load, Press, Run, Say, Wait

ORDER = 27
TITLE = "Script pages"
HELP = "panel/pages"
MEDIA = "takes"  # The Cosmonaut, scene 16's dailies, named by slate (transcribed already)
BIN = "Scene 16"
SEQUENCE = {"name": "Scene 16", "size": (1920, 1080), "rate": (24000, 1001)}

# The script's file (a file: a "~/" "path" argument would be made as a folder).
SCRIPT = os.path.join(os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials"), "footage", "script", "Scene 16.fountain")
TAKES = ["16A-1", "16A-2", "16A-3", "16A-4", "16B-1", "16B-2", "16C-1", "16C-2", "16C-3", "16D-1", "16D-2", "16D-3"]

SETUP = []

NEEDS = """Adding the takes: dropping clips from a bin on the Page is a drag between
panels; the takes are chosen in the bin (Choose) and added with script.add_takes, which
is what the drop runs.

Lining up runs as the takes come in; no WaitFor names it, so a Wait stands in.

Still only said: dragging down a take's column to make a selection, and Splice all."""

LINES = [
    Say("The Page shows the script's pages a scene at a time, with that scene's takes. Open it from the tool strip.",
        Run("window.page"), after=0.8),
    Say("The project keeps one script for the whole production. Load it once, with Load script, at the top of the Page: "
        "a PDF, Final Draft, or Fountain.",
        Run("script.bring_in", {"path": SCRIPT}), Run("script.show_scene", {"scene": "16"}), after=1.2),
    Say("The Page shows the pages the scene is on, its own lines in full, and the rest dimmed. Each speech has its number beside it."),
    Say("Drag clips from a bin onto the Page, and they become the scene's takes.",
        Choose(*TAKES), Run("script.add_takes", {"scene": "16", "clips": ["@" + t for t in TAKES]}), Wait(8.0), after=0.8),
    Say("Give the Page room: drag the divider beside it.", Drag("divider", ("pages", 0), ("pages", 560)), after=1.0),
    Say("Each take is lined up against the scene's lines, from its transcript. Beside the page, a narrow column for each take, "
        "every cell level with its line."),
    Say("Blue is said as written, striped amber said differently, a dashed box skipped, and a red cross where a pass stopped."),
    Say("Load a take in the source monitor, and it opens over the page, in a lane of its own beside the lines.",
        Load("16D-3"), after=1.5),
    Say("A take is split into passes wherever it goes back over the page, each pass with its own note."),
    Say("Open another. Under each line, its own words show where it said them differently.", Load("16A-4"), after=1.5),
    Say("Down the left, each setup can be hidden, combined into one column, or open, a column for each take.",
        Press("pages", "Combine these"), Wait(1.5), Press("pages", "Open these"), after=1.0),
    Say("Drag down a take's column, from one line to another, and those lines of it are a selection. Splice all lays "
        "every selection in at the record playhead, in order."),
    Say("That's the script's page, and its takes beside it."),
]
