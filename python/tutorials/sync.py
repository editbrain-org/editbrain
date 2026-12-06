"""Sync: picture and sound put on one clock, by marks, by Sync… (the Sync panel's steps)
and by eye and ear in Sync mode (docs/tutorials.md; help: panel/sync).

The footage is take 3 of scene 16's second setup, as it was shot: two cameras at once
(Camera A on the man in the cap, Camera B on the man in the jacket), each with its own
scratch sound, and the sound recorder's file, each started at its own moment. A clapper
closes before the action, seen by both cameras and heard by all three: about 38.4 s into
Camera A, 39.1 s into Camera B and 37.5 s into Recorder (shared with multicam.py and
live_edit.py).
"""

from . import Choose, Focus, Key, Load, Press, Run, Say, Seek, Wait

ORDER = 26
TITLE = "Sync"
HELP = "panel/sync"
MEDIA = "shoot"  # The Cosmonaut, scene 16, setup 2, take 3: two cameras and the recorder
BIN = "Take 3"
SEQUENCE = None  # Sync mode shows a sequence of its own

CLAP = {"Camera A": 920 / 24, "Camera B": 936 / 24, "Recorder": 37.42}  # a Seek's seconds: frames over 24

NEEDS = """The Sync panel's steps run on threads of their own: each is given a Wait
(2 s for the check and the devices, 8 s for Sync by sound); a step pressed while one is
still running is ignored by the panel."""

LINES = [
    Say("Syncing puts a shoot's clips on one clock, so every camera and recorder lines up. Nothing is written to "
        "any of your files."),
    Say("The simplest way is by marks. Mark in at the sync point on the picture clip: here, the clap.",
        Load("Camera A"), Seek(CLAP["Camera A"]), Key("i"), after=0.8),
    Say("Then on its sound clip, at the same clap.", Load("Recorder"), Seek(CLAP["Recorder"]), Key("i"), after=0.8),
    Say("Choose both in the bin, right-click, and Sync by marks. The synced clip appears beside the picture's.",
        Choose("Camera A", "Recorder"), Run("sync.by_marks", {"clips": ["@Camera A", "@Recorder"]}), after=1.2),
    Say("For a whole shoot, choose its clips and Sync, from the right-click. The Sync panel has four steps.",
        Run("sync.clips"), after=1.0),
    Say("Check the clips reads each one's timecode, camera and sound, and lists what needs your eye. Nothing changes.",
        Press("sync", "1 · Check the clips"), Wait(2.0), after=0.8),
    Say("Apply devices and roles gives each clip its camera or recorder, and a role: the recorder's sound is the reference.",
        Press("sync", "2 · Apply devices and roles"), Wait(2.0), after=0.8),
    Say("Sync by sound places every clip on the clock by matching its sound to the recorder's. It takes a few seconds.",
        Press("sync", "3 · Sync by sound"), Wait(8.0), after=1.0),
    Say("The table shows where each clip starts on the clock, its drift, and how sure the match is."),
    Say("Sync mode is for one clip after another, by eye and ear. A bar across the timeline says the next step.",
        Run("sync.mode"), after=0.8),
    Say("Double-click a clip with picture. All of it goes into the timeline. Mark in on the record monitor at its sync point.",
        Load("Camera B"), Focus("record"), Seek(CLAP["Camera B"]), Key("i"), after=0.8),
    Say("Double-click the sound clip. Mark in at its sync point, and double-click it again: it drops in below, the marks lined up.",
        Load("Recorder"), Focus("source"), Seek(CLAP["Recorder"]), Key("i"), Load("Recorder"), after=1.0),
    Say("Slip it until it is right: comma and full stop move the sound a frame earlier or later.",
        Key("."), Wait(0.5), Key(","), after=0.8),
    Say("Enter makes the synced clip, and clears the timeline for the next.", Key("enter"), after=1.0),
    Say("Turn Sync mode off the same way, and the record monitor gets its cut back.", Run("sync.mode")),
]
