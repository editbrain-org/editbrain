"""Bringing in media: a folder ingested into a bin, its jobs on the Media tab, the activity
in the status bar, proxies made in the background (docs/tutorials.md; help:
task/ingesting). Where media goes, and the library made at the first ingest, are
Setting up's (setting_up.py)."""

import os

from . import Focus, Pick, Press, Run, SCENE16, Say, Wait, WaitFor, With, take

ORDER = 20
TITLE = "Bringing in media"
HELP = "task/ingesting"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

HOME = os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials")
MORE = os.path.join(HOME, "media", "more")  # ingested in the recording: four takes of scene 4, as H.264

# A short cut on the record monitor, so Make missing proxies has something to make.
SETUP = [*take("Cap CU 3", 956, 993), *take("Jacket CU 3", 1009, 1088)]
NEEDS = [
    "Footage: ~/editbrain-tutorials/media/more, four takes of another scene (6 s each, cut from the same dailies with "
    "ffmpeg) as H.264 .mp4, so ingest copies them into the library as DNxHR and the jobs are seen going.",
    "The folder is ingested with Ingest files into the bin given the folder (the runner can't fill the file chooser).",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll bring media into a project."),
    Say("Ingest brings files into the project's library. A file editbrain can play as it is, such as DNxHR, is used in place. "
        "Anything else is copied into the library as DNxHR first, and the original is left where it was."),
    Say("In a bin, choose Ingest files into the bin, from Bin, More in a bin, or the top toolbar's button. "
        "Choose the files, or a whole folder. The first time, it asks which media location the project's library goes in.",
        With(Run("bin.ingest", {"paths": [MORE]}), Pick("tutorials"), Press("dialog", "OK")), after=1.0),
    Say("The Media tab of the Projects window comes forward, so you can see them going. Each job shows below the files as it goes.",
        Wait(2.0)),
    Say("Meanwhile, the right of the status bar says what's working, with a turning spinner. Click it for the jobs.", Wait(1.5)),
    Say("Waveforms and pictures for the bins are made as it goes, and editing carries on.",
        WaitFor("ingest", say="Once the files are in")),
    Say("Ingest is usually gentle, staying out of editing's way. When a whole shoot is coming in, tick Fast-track: "
        "I'm not editing, and it goes as fast as the machine can."),
    Say("Click Bins at the top of the tool strip, and the bin is back. Each file has become a clip there, once it was ready.",
        Run("shell.show_bins"), after=1.5),
    Say("Files or folders dropped from the desktop onto a bin come in the same way."),
    Say("Proxies are smaller copies, for a slow drive or shared storage. Play, Proxies, says which play on this machine."),
    Say("Make missing proxies makes every one the sequence lacks, in the background, the frames under the playhead first.",
        Focus("record"), Run("playback.make_missing_proxies"), after=1.0),
    Say("A small dial at the foot of the tool strip fills as they're made. It waits while you play, so playback is never touched.",
        Wait(2.0)),
    Say("That's media brought in."),
]
