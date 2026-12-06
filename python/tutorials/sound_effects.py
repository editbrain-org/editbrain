"""Sound effects and buses: inserts and where they go, an EQ and its panel, noise
reduction and learning its floor, the Dialogue clean-up chain, a bus (docs/tutorials.md;
help: task/sound, panel/mixer, panel/eq, panel/noise_reduction)."""

from . import Click, Drag, Fill, Find, Focus, Key, Press, Row, Run, SCENE16, SCENE16_CUT, Say, Seek, Type, Wait

ORDER = 6
TITLE = "Sound effects and buses"
HELP = "task/sound"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = SCENE16

# The scene's three lines, each whole, the timeline fitted to them.
SETUP = [
    *SCENE16_CUT,
    Run("timeline.zoom_fit"),
    Drag("divider", ("bin", 0), ("bin", 170)),  # room for the Mixer's strips and a bus
]

LINES = [
    Say("Sound can go through effects, called inserts, at four places: a clip, a track, a bus, or the master."),
    Say("For a clip's own sound, choose it alone in the timeline, with an Alt click, and use plus Add insert in the Inspector's Inserts.",
        Click("timeline", ("item", "A1", 1, 0.5), mods="alt"), Run("inspector.window"), Find("inspector", "Inserts"), after=1.0),
    Say("Open the Audio Mixer with Control Shift A. Each track's strip has plus Insert, for the track's mix, and the master has its own.",
        Key("ctrl+shift+a"), after=1.0),
    Say("Each offers the chain presets, editbrain's own effects, and audio plugins. Add an EQ.",
        Press("mixer", "+ Insert"), Wait(1.0), Type("eq"), Wait(0.8), Row("dialog", "Parametric Eq"), after=1.0),
    Say("Its settings open in the EQ panel: the curve, over the spectrum of what goes in and what comes out, and the bands below it."),
    Say("Drag a band's handle across for its frequency, and up and down for its gain. Play, and hear it as you go.",
        Focus("record"), Seek(0), Key("space"),
        Drag("panel:eq", ("#Spectrum", 0, 0.5, 0.5), ("#Spectrum", 0, 0.62, 0.3), seconds=1.8), Wait(1.5), Key("space")),
    Say("For noise, add DeNoise. Its settings open in the Noise Reduction panel.",
        Key("ctrl+shift+a"), Press("mixer", "+ Insert"), Wait(0.8), Type("denoise"), Wait(0.8), Row("dialog", "DeNoise"), after=1.0),
    Say("Reduction is how far the noise is turned down. Tracked follows the noise as it goes, with nothing to set up."),
    Say("Or mark in and out round a second of room tone, and press Learn from the marks.",
        Focus("record"), Seek(60 / 24), Key("i"), Seek(84 / 24), Key("o"), Press("noise_reduction", "Learn from the marks"), after=1.0),
    Say("The Dialogue clean-up preset puts on a whole chain at once: declick, dehum, denoise and EQ.",
        Key("ctrl+shift+a"), Press("mixer", "+ Insert"), Wait(1.0), Row("dialog", "Dialogue clean-up"), after=1.0),
    Say("Add bus, in the Mixer, adds a submix: a strip after the tracks.", Run("audio.add_bus"), after=1.0),
    Say("At the foot of each track's strip, Master chooses the bus it feeds. The tracks fed to it are summed through its inserts and fader, into the master.",
        Click("panel:mixer", "→ Master", menu=("Bus 1",)), after=1.0),
    Say("That's sound effects and buses."),
]
