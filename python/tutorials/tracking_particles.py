"""Tracking and particles: a point tracked through a shot, and sparks born where it was
(docs/tutorials.md; help: panel/tracking, panel/particles)."""

from . import Click, Focus, Key, Pick, Press, Run, SCENE16, Say, Seek, Wait, WaitFor, take

ORDER = 30
TITLE = "Tracking and particles"
HELP = "panel/tracking"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

# The badge on the man's cap in his close-up, as parts of the picture on the shot's first
# frame: small, bright, and it moves with his head.
BADGE = (0.70, 0.10)

# The shot in the sequence (94 frames of it), the record playhead at its start.
SETUP = [*take("Cap CU 3", 956, 1050), Run("timeline.zoom_fit"), Focus("record"), Seek(0.0)]
NEEDS = [
    "The badge's place was read off the shot's first frame by eye: check the track holds on it.",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll track a point through a shot, and have particles follow it."),
    Say("Open Tracking from the tool strip. It works on the shot under the active monitor's playhead.",
        Run("window.tracking"), after=1.2),
    Say("Click Add a point, then click the picture where it goes: something with texture that moves with the shot, "
        "like the badge on his cap.", Press("tracking", "Add a point"), Click("record", BADGE), after=0.8),
    Say("Track forward follows the point from this frame to the end of the shot. It runs in the background, "
        "and waits while a monitor plays.", Press("tracking", "Track forward ▶▶"), WaitFor("passes", say="Once it's tracked")),
    Say("The pattern box is what is followed. The dashed search box is how far it may move from one frame to the next."),
    Say("The graph shows how sure it was, frame by frame: green where the pattern matched well, amber where it barely did. Look there first."),
    Say("Where it slipped, drag the point to where it should be on that frame, and what came after is tracked again from there."),
    Say("Now the particles. Bin, New, Particles, makes a particle clip from a look, and cuts it in above the cut, like a title.",
        Focus("record"), Seek(0.0), Run("particles.new", {"look": "sparks", "name": "Sparks"}), after=1.5),
    Say("The Particles panel opens on it. In From, choose a tracked point, and the point you tracked.",
        Pick("A tracked point"), after=1.0),
    Say("Particles are then born where that point was at each moment, so the sparks fly off the badge as he moves."),
    Say("Amount, Life, Speed and Size shape them. Change seed throws them again: the same look, other particles."),
    Say("Play it. Any frame is drawn straight away, so scrubbing, playing and rendering always show the same picture.",
        Focus("record"), Seek(0.0), Key("space"), Wait(2.6), Key("space")),
    Say("That's a point tracked, and particles following it."),
]
