"""Stabilizing: a shot analyzed in the cut, played steadied, before and after, Smooth and
Lock, and the settings (docs/tutorials.md; help: task/stabilize)."""

from . import Drag, Find, Focus, Key, Press, Run, SCENE16, SCENE16_SHOTS, Say, Seek, Wait, WaitFor

ORDER = 15
TITLE = "Stabilizing"
HELP = "task/stabilize"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16
F = 1 / 24  # a frame, as a Seek's seconds

# The scene's three shots in picture only (cuts at frames 61 and 122): the wide shot in
# the middle is the one steadied.
SETUP = [*SCENE16_SHOTS, Run("timeline.zoom_fit")]

NEEDS = [
    "A properly shaky handheld shot: the scene's dailies move only a little, so the steadying is hard to see. "
    "A walking or run-and-gun shot (to find, with its license) would show it better.",
]


def play():
    """The wide shot played from its first frame to its last."""
    return [Focus("record"), Seek(61 * F), Key("space"), Wait(2.5), Key("space"), Seek(90 * F)]


LINES = [
    Say("In this tutorial you'll steady a handheld shot in the cut. Nothing is rendered or replaced, and it stays live."),
    Say("Park the record monitor on the shot, and open the Inspector with Control Shift I.",
        Focus("record"), Seek(90 * F), Key("ctrl+shift+i"), after=1.0),
    Say("Play it first, to see the shake.", *play()),
    Say("In the Stabilize section, pick the Motion: Move, turn and scale suits most handheld shots. Then press Analyze.",
        Find("inspector", "Stabilize"), Press("inspector", "Move, turn and scale"), Press("inspector", "Analyze")),
    Say("The analysis runs in the background over the item's frames, waiting while you play. A banner shows how far it has got.",
        WaitFor("passes", say="Once it's analyzed")),
    Say("When it finishes, the shot plays steadied, and its name in the timeline says Stabilized.", *play()),
    Say("Stabilize On, turned off, shows the shot as it was, for before and after. The analysis is kept.",
        Run("stabilize.toggle"), *play(), Run("stabilize.toggle")),
    Say("The Mode starts as Smooth: it keeps the camera's own move, and takes out the shake."),
    Say("Lock holds the shot still, as if on a tripod. It needs more zoom.", Run("stabilize.lock"), *play()),
    Say("Smoothness is how many frames the camera's path is smoothed over. Strength is how much of the correction is used, and can be keyframed.",
        Run("stabilize.lock"), Drag("panel:inspector", ("Smoothness", 0.4, 0.5), ("Smoothness", 0.7, 0.5)), after=0.8),
    Say("Framing Crop zooms in just enough to hide the edges the correction leaves, up to Most zoom."),
    Say("A thin strip along the item's foot shows how sure the analysis was: red where it dropped."),
    Say("That's stabilizing."),
]
