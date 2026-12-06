"""Transcription: the words heard in the footage, fixed where they're wrong, and who says
them (help: task/ingesting, Transcription, and panel/transcript). Cutting by the words is
the next tutorial's (transcript.py)."""

from . import Focus, Key, Load, Run, Say, Seek, Type, Wait, WaitFor

ORDER = 15.5
TITLE = "Transcription: words and speakers"
HELP = "panel/transcript"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (transcribed already, in their library)
BIN = "Scene 16"
SEQUENCE = None
SETUP = []
CLIP = "Cap CU 3"
AGAIN = "Woman 1"  # the take transcribed in the recording
F = 1 / 24  # a frame, as a Seek's seconds
NEEDS = [
    "The dailies come transcribed, so one take (Woman 1) is transcribed again to show it going, and its speakers found again.",
    "The words fixed are words 81 and 82 of Cap CU 3's transcript as large-v3 heard it: 'Here, have your mind.' for "
    "'You're out of your mind.' Speaker 8 there is the man in the cap.",
    "Choosing a word with the mouse isn't shown: the fix is made by its command.",
]

LINES = [
    Say("editbrain hears the words in your footage, so you can read them, find them, and cut by them."),
    Say("To transcribe, choose the files on the Media tab and choose Transcribe.",
        Key("ctrl+o"), Wait(0.8), Run("media.transcribe", {"keys": [f"@media:{AGAIN}"], "again": True}), after=1.0),
    Say("It runs in the background. The right of the status bar says how far, and you can go on working.", Wait(1.5)),
    Say("Or turn on Transcribe when ingesting, and every file is transcribed as it comes in.",
        WaitFor("transcribing", say="Transcribed")),
    Say("Load a clip, and open the Transcript panel.", Key("ctrl+o"), Load(CLIP), Run("window.transcript"), after=1.0),
    Say("Every word is here, as it was heard. Play the clip, and each word lights up as it's said.",
        Focus("source"), Seek(950 * F), Key("space"), Wait(5.0), Key("space"), after=0.5),
    Say("When a word is heard wrong, choose it, press F2, and type what was really said. The word as it was heard is kept, to bring back.",
        Run("transcript.correct_word", {"media": f"@media:{CLIP}", "word": 81, "text": "You're"}),
        Run("transcript.correct_word", {"media": f"@media:{CLIP}", "word": 82, "text": "out of"}), after=1.0),
    Say("Find suspect words points out the ones likely not speech: words the transcriber was unsure of, or heard in the quiet.",
        Run("transcript.fixing"), Run("transcript.find_suspects"), after=1.0),  # it's shown with Fix words on
    Say("Every fix is one step to undo.", Run("transcript.undo"), Run("transcript.redo"), after=0.6),
    Say("editbrain can also tell who is speaking. Choose Find speakers on the Media tab.",
        Key("ctrl+o"), Wait(0.6), Run("media.find_speakers", {"keys": [f"@media:{AGAIN}"], "again": True}),
        WaitFor("transcribing", say="Speakers found"), Key("ctrl+o")),
    Say("Speakers come as Speaker 1, Speaker 2, and so on. Rename one, and the name is kept with the take, in every project that uses it.",
        Run("transcript.rename_speaker", {"name": "The man in the cap", "media": f"@media:{CLIP}", "index": 7}), after=1.0),
    Say("If a line is put to the wrong speaker, choose its words and say who speaks them, with Spoken by."),
    Say("And Control F finds words, in this clip or in every clip in the project.",
        Run("window.transcript"), Focus("transcript"), Key("ctrl+f"), Type("toss a coin", enter=True), after=1.2),
    Say("Next: cutting by these words."),
]
