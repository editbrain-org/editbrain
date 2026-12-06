"""How editbrain is built: the engine, its API, the shell, the helpers in processes of their
own, where work is kept, and several machines in one project. Not a tutorial: a
description with diagrams, to help understand its underpinnings. Facts from docs/engine.md, docs/api.md, docs/panels.md,
docs/shared-projects.md."""

from . import Say, Scene, Show
from . import diagrams as D

ORDER = 40
KIND = "explainer"
TITLE = "How editbrain is built"
HELP = "start"
MEDIA = ""
NEEDS = []

B, A, Wd, H = D.box, D.arrow, D.words, D.heading

SCENES = {
    "parts": {
        "title": H("Three parts"),
        "shell": B(160, 330, 520, 260, "The shell", "Python and Qt:\npanels, menus, keys", D.SOURCE),
        "engine": B(1240, 330, 520, 260, "The engine", "Rust: it plays, edits\nand keeps your work", D.RECORD),
        "api": A(690, 460, 1230, 460, "the API", both=True) + Wd(960, 530, "commands, questions,\nand a stream of what changed", 24, D.DIM),
        "project": B(700, 780, 520, 200, "Your project", "on your drives", D.OK) + A(1400, 600, 1130, 770, "", D.TEXT),
    },
    "engine": {
        "title": H("Inside the engine"),
        "decode": B(120, 270, 360, 200, "Decode", "camera files,\nframe by frame", D.RECORD, 32),
        "cache": B(560, 270, 360, 200, "Cache", "frames kept\nin memory", D.RECORD, 32) + A(482, 370, 556, 370),
        "comp": B(1000, 270, 360, 200, "Compositor", "the GPU puts the\nlayers together", D.RECORD, 32) + A(922, 370, 996, 370),
        "mon": B(1440, 270, 360, 200, "Monitors", "drawn into the\nshell's windows", D.SOURCE, 32) + A(1362, 370, 1436, 370),
        "sound": B(120, 620, 360, 200, "Sound", "read, mixed, and\nthrough its effects", D.OK, 32),
        "out": B(560, 620, 360, 200, "Sound out", "the master clock", D.OK, 32) + A(482, 720, 556, 720),
        "transport": B(1000, 620, 360, 200, "Transport", "play, J K L:\npicture kept in step", D.WARN, 32) + A(922, 720, 996, 720, "time"),
        "model": B(1440, 620, 360, 200, "The project", "bins, sequences,\nundo", D.INFO, 32),
    },
    "api": {
        "title": H("One way in, for everything"),
        "core": B(760, 430, 400, 200, "The engine's API", "on a local socket", D.RECORD),
        "shell": B(160, 250, 420, 170, "The shell", "everything you do", D.SOURCE, 30) + A(582, 335, 756, 470),
        "scripts": B(160, 660, 420, 170, "Scripts", "the same commands", D.INFO, 30) + A(582, 745, 756, 590),
        "checks": B(1340, 250, 420, 170, "The checks", "editbrain tested\nas you use it", D.OK, 30) + A(1338, 335, 1164, 470),
        "ai": B(1340, 660, 420, 170, "AI", "the Assistant,\nother AI tools", D.WARN, 30) + A(1338, 745, 1164, 590),
        "note": Wd(960, 940, "What the shell can do, a script can do: nothing is hidden behind the window.", 28, D.DIM),
    },
    "shell": {
        "title": H("The shell: commands with names"),
        "commands": B(760, 400, 400, 220, "Commands", "each with a name,\nand help of its own", D.SOURCE),
        "keys": B(160, 230, 420, 160, "Keys", "any key can change", D.INFO, 30) + A(582, 310, 756, 450),
        "menus": B(160, 630, 420, 160, "Menus", "and right-clicks", D.INFO, 30) + A(582, 710, 756, 580),
        "buttons": B(1340, 230, 420, 160, "Buttons", "toolbars you arrange", D.INFO, 30) + A(1338, 310, 1164, 450),
        "palette": B(1340, 630, 420, 160, "Control K", "find any command\nby its name", D.INFO, 30) + A(1338, 710, 1164, 580),
        "panels": B(660, 800, 600, 170, "Panels", "each a kind: built in, or your own", D.OK, 30),
    },
    "helpers": {
        "title": H("Heavy work, in processes of its own"),
        "engine": B(760, 420, 400, 220, "The engine", "", D.RECORD),
        "ingest": B(160, 200, 400, 170, "Ingest", "copies, proxies,\nrenders", D.INFO, 30) + A(562, 285, 756, 460),
        "words": B(160, 450, 400, 170, "Transcriber", "hears the words", D.INFO, 30) + A(562, 535, 756, 535),
        "speech": B(160, 700, 400, 170, "Speech", "voices, dialogue", D.INFO, 30) + A(562, 785, 756, 610),
        "plugins": B(1360, 200, 400, 170, "Plugin host", "one for each\naudio plugin", D.OK, 30) + A(1358, 285, 1164, 460),
        "gen": B(1360, 450, 400, 170, "Generators", "shots made here\nor by a service", D.WARN, 30) + A(1358, 535, 1164, 535),
        "avid": B(1360, 700, 400, 170, "Avid converter", "reads, never writes", D.SOURCE, 30) + A(1358, 785, 1164, 610),
        "note": Wd(960, 960, "One that stops can't take editbrain down with it.", 30, D.DIM),
    },
    "storage": {
        "title": H("Where your work is kept"),
        "file": B(160, 250, 560, 200, "Reel 1.ebp", "the project's file:\nan index of its bins", D.OK),
        "bins": B(160, 560, 560, 280, "Reel 1 Bins", "a file for each bin\nand each sequence,\neach person's undo", D.OK),
        "library": B(1200, 250, 560, 200, "The library", "editbrain's copies\nof your media", D.RECORD),
        "places": B(1200, 560, 560, 280, "Media locations", "folders on your drives,\na part of the library\nfor each machine", D.RECORD),
        "link": A(724, 700, 1196, 360, "") + Wd(960, 900, "a clip plays its media\nby an id, never a path", 30, D.TEXT),
    },
    "sharing": {
        "title": H("Several machines, one project"),
        "store": B(610, 680, 700, 220, "Shared storage", "the project and its library", D.OK),
        "you": B(160, 250, 440, 190, "Your machine", "its own engine and shell", D.SOURCE, 30) + A(380, 444, 700, 676),
        "sam": B(740, 250, 440, 190, "Sam's machine", "the same project", D.INFO, 30) + A(960, 444, 960, 676),
        "jo": B(1320, 250, 440, 190, "Jo's machine", "the same project", D.INFO, 30) + A(1540, 444, 1220, 676),
        "holds": Wd(960, 1000, "Each bin and each sequence is changed by whoever holds it.", 30, D.TEXT),
    },
    "end": {
        "title": H("editbrain"),
        "list": Wd(960, 360, "An engine that plays, edits and keeps.\nA shell that drives it, by commands with names.\n"
                   "One way in, for you, your scripts, the checks and AI.\nHeavy work in processes of its own.\n"
                   "Your work in files, your media by id.", 38, D.TEXT),
    },
}

LINES = [
    Scene("parts"),
    Say("editbrain is made of three parts.", Show("title")),
    Say("The engine, written in Rust. It plays your footage, makes every edit, and keeps your work.", Show("engine")),
    Say("The shell, written in Python. It's the window you see: the panels, the menus and the keys.", Show("shell")),
    Say("They talk through the engine's API: commands, questions, and a stream of everything that changes.", Show("api")),
    Say("And your project, on your drives, which only the engine reads and writes.", Show("project")),
    Scene("engine"),
    Say("Inside the engine, picture runs down a line. Camera files are decoded, frame by frame.", Show("title", "decode")),
    Say("Frames are kept in memory, so playing back over them is instant.", Show("cache")),
    Say("The graphics card puts the layers together: picture, titles, effects, color.", Show("comp")),
    Say("And the engine draws straight into the shell's monitors.", Show("mon")),
    Say("Sound is read and mixed, through its effects, and the sound card's clock is the master clock.", Show("sound", "out")),
    Say("Transport keeps the picture in step with it, and the project's bins and sequences live here too.", Show("transport", "model")),
    Scene("api"),
    Say("Everything goes in one way: the engine's API, on a socket on this machine.", Show("title", "core")),
    Say("The shell uses it for everything you do.", Show("shell")),
    Say("Scripts use the very same commands. So do the checks that test editbrain, and the Assistant and other AI tools.",
        Show("scripts", "checks", "ai")),
    Say("Nothing is hidden behind the window: what the shell can do, a script can do.", Show("note")),
    Scene("shell"),
    Say("In the shell, everything you can do is a command, with a name, and help of its own.", Show("title", "commands")),
    Say("A key, a menu, a button, or Control K's palette all run the same command, so any key can be changed.",
        Show("keys", "menus", "buttons", "palette")),
    Say("Panels are kinds, built in or your own, arranged in layouts you keep.", Show("panels")),
    Scene("helpers"),
    Say("Heavy work runs in processes of its own, beside the engine.", Show("title", "engine")),
    Say("Ingest, which copies and converts your media. The transcriber, which hears the words. The speech worker, for voices.",
        Show("ingest", "words", "speech")),
    Say("A host for each audio plugin, the generators, and the Avid converter, which only ever reads.",
        Show("plugins", "gen", "avid")),
    Say("So one that stops can't take editbrain down with it.", Show("note")),
    Scene("storage"),
    Say("Your work is kept in files. The project file is an index of its bins.", Show("title", "file")),
    Say("Beside it, a folder holds a file for each bin and each sequence, so a bin is read only when it's opened.", Show("bins")),
    Say("Media goes in a library: editbrain's own copies, in media locations on your drives.", Show("library", "places")),
    Say("A clip plays its media by an id, never by a path, so a drive mounted somewhere else is found again.", Show("link")),
    Scene("sharing"),
    Say("Put the project on shared storage, and several machines can work in it at once.", Show("title", "store", "you", "sam", "jo")),
    Say("Each bin and each sequence is changed only by whoever holds it, and everyone sees the changes.", Show("holds")),
    Scene("end"),
    Say("That's editbrain: an engine that plays and keeps, a shell that drives it by commands with names, "
        "one way in for everything, and your work in plain files.", Show("title", "list")),
]
