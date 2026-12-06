"""Painting: the paint tools on the record monitor, Clone and Blur on a stretch of a shot
(Extend to here), the brush, the strokes in the Inspector and the paint drawer
(docs/tutorials.md; help: task/paint)."""

from . import Click, Drag, Find, Focus, Key, Run, SCENE16, Say, Seek, take

ORDER = 14
TITLE = "Painting"
HELP = "task/paint"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16
F = 1 / 24  # a frame, as a Seek's seconds

# The cap's close-up (to frame 38), then five seconds of the wide shot (38 to 158), the
# shot painted.
SETUP = [*take("Cap CU 3", 956, 993), *take("Wide 2", 2420, 2540), Run("timeline.zoom_fit")]

NEEDS = []

LINES = [
    Say("In this tutorial you'll paint a quick fix on a stretch of a shot: a clone, and a blur."),
    Say("Painting is for quick fixes without leaving the cut: a boom dipping in, a logo, a dust spot, a wire."),
    Say("Park the record monitor on the shot, and choose Paint on the monitor, in Sequence, Picture.",
        Focus("record"), Seek(60 * F), Run("paint.window"), after=1.0),
    Say("The record monitor's header shows the paint tools. Each stroke plays as you paint it, and is one undo step."),
    Say("Clone paints a copy of another part of the picture.", Run("paint.tool_clone"), after=0.8),
    Say("Alt-click where it copies from, then paint where it should go. A cross shows the source as you paint.",
        Click("record", (0.9, 0.2), mods="alt"), Drag("record", (0.12, 0.2), (0.3, 0.24), seconds=1.6), after=1.0),
    Say("A stroke is on the frame it was painted on. Go to the frame it should reach, and press Extend to here.",
        Seek(110 * F), Run("paint.extend_here"), after=1.0),
    Say("Blur softens the picture under the brush.", Run("paint.tool_blur"), after=0.8),
    Say("The square bracket keys make the brush smaller and bigger. It's drawn on the picture as a circle its size.",
        Run("paint.smaller"), Run("paint.smaller"), Run("paint.bigger"), Run("paint.bigger"), Run("paint.bigger")),
    Say("Shift while painting, or Hold in the header, makes a stroke last the whole item.",
        Drag("record", (0.42, 0.42), (0.52, 0.46), mods="shift", seconds=1.4), after=0.8),
    Say("The Inspector's Paint section lists the item's strokes, each with its tool, its frames, and an eye to hide it.",
        Key("ctrl+shift+i"), Find("inspector", "Paint"), after=1.0),
    Say("In the timeline, a track's paint drawer, Alt P, shows every stroke as a bar over its frames. Drag a bar's end to lengthen it.",
        Focus("timeline"), Key("alt+p"), after=1.2),
    Say("Escape puts the tools away.", Run("paint.done")),
    Say("Each stroke is kept as the line you painted, and drawn again on every frame it's on. That's painting."),
]
