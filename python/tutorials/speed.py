"""Speed changes: slow motion (by Fit to fill), its sound as varispeed, backwards, a freeze
frame and a ramp shaped in the keyframe drawer, and the Speed box (docs/tutorials.md;
help: task/speed)."""

from . import Focus, Key, Load, Press, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait, With, take

ORDER = 10
TITLE = "Speed changes"
HELP = "task/speed"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16
F = 1 / 24  # a frame, as a Seek's seconds

# The scene's three lines (cuts at frames 38 and 118, to 143), then five seconds of the
# wide shot (143 to 264) for the freeze and the ramp.
SETUP = [*SCENE16_CUT, *take("Wide 2", 2420, 2540), Run("timeline.zoom_fit")]

NEEDS = [
    "The ramp's key dragged down in the keyframe drawer: done as the drawer's Add keyframe on its soloed Speed line "
    "and the keys taken down by 60 steps, as the down key does a step at a time.",
]

LINES = [
    Say("In this tutorial you'll change how fast shots play. A speed change is the item's own: the clip is untouched."),
    # Fit to fill: 25 frames of the source ("You're out of your mind.") over 50 of the record plays at 50%.
    Say("Fit to fill makes slow motion. Mark a stretch on the source monitor.",
        Load("Cap CU 3"), Seek(1074 * F), Key("i"), Seek(1098 * F), Key("o")),
    Say("Then a longer one on the record monitor, here twice as long.",
        Focus("record"), Seek(38 * F), Key("i"), Seek(87 * F), Key("o")),
    Say("Fit to fill puts the source's stretch in at the speed that fits: fifty percent.", Run("editbrain.fit_to_fill"), after=1.0),
    Say("Its sound is left out, unless it's set to Varispeed, as tape: slower is lower.",
        Seek(50 * F), Run("speed.sound", {"sound": "varispeed"}), Seek(38 * F), Key("space"), Wait(2.3), Key("space")),
    Say("Backwards plays the same frames the other way round. It's in the clip's right-click Speed menu.",
        Seek(128 * F), Run("speed.backwards"), Seek(118 * F), Key("space"), Wait(1.2), Key("space")),
    Say("Freeze frame holds the frame at the record playhead, for two seconds, over what follows.",
        Seek(150 * F), Run("speed.freeze_frame", {"seconds": 2, "how": "overwrite"}), Seek(144 * F), Key("space"), Wait(2.4), Key("space")),
    Say("For a ramp, park on a shot and choose Add a speed keyframe.", Focus("timeline"), Seek(205 * F), Run("speed.add_key")),
    Say("Open the keyframe drawer with Alt K. Its Speed line shapes the ramp.",
        Key("alt+k"), Run("timeline.solo_keys", {"setting": "speed"})),
    # The drawer's Add keyframe (on its soloed Speed line) chooses the key it adds, so
    # keys_down has it (speed.add_key chooses none); on V1 alone.
    Say("Add a key further on, and take it down to forty percent. The speed changes smoothly between them.",
        Seek(240 * F), Run("timeline.add_keyframe", {"track": "@track:V1"}), Run("timeline.keys_down", {"steps": 60}), after=1.0),
    Say("Play the ramp.", Seek(200 * F), Key("space"), Wait(3.5), Key("space")),
    Say("Any other speed is in the Speed box, in Clip, Speed. Back to a hundred percent takes a change off.",
        Seek(128 * F), With(Run("speed.box"), Wait(2.0), Press("dialog", "Cancel"))),
    Say("That's speed changes."),
]
