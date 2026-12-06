"""Sound levels: the level line, a clip's gain, waveforms drawn taller, the Audio
Mixer's Tracks and Clips, muting and soloing, loudness (docs/tutorials.md; help:
task/sound)."""

from . import Click, Drag, Fill, Focus, Key, Load, Press, Run, SCENE16, SCENE16_CUT, Say, Seek, Wait, With

ORDER = 5
TITLE = "Sound levels"
HELP = "task/sound"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

# The scene's three lines, each whole, the timeline fitted to them.
SETUP = [
    *SCENE16_CUT,
    Run("timeline.zoom_fit"),
    Drag("divider", ("bin", 0), ("bin", 120)),  # room for the Mixer's strips
]

LINES = [
    Say("Every sound item and every sound track has a level and a pan of its own. "
        "What you hear is the clip's gain, times the track's level, times the item's."),
    Say("Make a sound track tall enough, and each item shows a line across it: its level.",
        Run("timeline.taller"), Run("timeline.taller"), Run("timeline.taller"), after=1.0),
    Say("Drag the line up or down to change it, and double-click it for zero dB.",
        Drag("timeline", ("level", "A1", 70), ("A1", 70, 0.2)), Wait(0.8), Click("timeline", ("level", "A1", 70), double=True), after=0.8),
    Say("For sound recorded too quietly, give the clip a gain of its own: Bin, Clip, Clip gain.",
        Load("Cap CU 3")),
    Say("Type a gain, here six dB. It lifts the clip everywhere it's used, and its waveforms show it.",
        With(Run("clip.gain"), Fill("dialog", "Gain for 1 clip, in dB (before its levels)", "6"), Press("dialog", "OK")), after=1.5),
    Say("Alt and the equals key draw every waveform taller, to see quiet sound. It changes how they look, never what you hear.",
        Key("alt+="), Wait(0.5), Key("alt+="), after=1.0),
    Say("Alt zero shows them as loud as they are.", Key("alt+0")),
    Say("Control Shift A opens the Audio Mixer: a fader, pan and meter for each sound track, and the mix's meters and loudness.",
        Key("ctrl+shift+a"), after=1.0),
    Say("With Tracks chosen, the faders set the tracks. With Clips, the clip under the record playhead on each track.",
        Run("audio.mixer_clips"), Wait(1.0), Run("audio.mixer_tracks")),
    Say("Levels change as you drag, without the sound stopping. Each drag is one undo step.",
        Focus("record"), Seek(0), Key("space"),
        Drag("panel:mixer", ("#Fader", 0, 0.8, 0.3), ("#Fader", 0, 0.8, 0.55), seconds=1.8), Wait(1.5), Key("space")),
    Say("Click M in a track's header to mute it. It's left out of playback, and of a render if the Output panel says so.",
        Click("header", ("A1", "mute")), after=1.0),
    Say("Click it again to bring it back. S solos the same way: while a track is soloed, the others of its kind are left out.",
        Click("header", ("A1", "mute")), Wait(0.6), Click("header", ("A1", "solo")), Wait(1.0), Click("header", ("A1", "solo"))),
    Say("Aim the mix's integrated loudness at your delivery's target: minus twenty-three for broadcast in Europe, "
        "minus twenty-four in the US."),
    Say("That's sound levels."),
]
