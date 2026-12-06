"""Converting an Avid project, described with diagrams, not recorded (it needs no footage).
File ▸ Import ▸ Avid project…: the window, Look and Convert, what comes over, the
markers left, the report (help: task/avid-conversion; docs/avid-conversion.md)."""

from . import Say, Scene, Show
from . import diagrams as D

ORDER = 24
KIND = "explainer"
TITLE = "Converting an Avid project"
HELP = "task/avid-conversion"
MEDIA = ""
NEEDS = []

B, A, Wd, H = D.box, D.arrow, D.words, D.heading


def field(y, label, value, id_colour=D.INFO):
    """A row of the Convert window, drawn: its label left, what's chosen right."""
    return (Wd(560, y + 46, label, 30, D.DIM, anchor="end")
            + f'<rect x="590" y="{y}" width="900" height="70" rx="10" fill="{D.BASE}" stroke="{D.LINE_STRONG}" stroke-width="2"/>'
            + Wd(620, y + 46, value, 30, D.TEXT, anchor="start"))


SCENES = {
    "what": {
        "title": H("An Avid project, brought over"),
        "avid": B(160, 300, 560, 300, "The Avid project", "bins, clips, subclips,\ngroups, sequences\nand its media", D.SOURCE),
        "eb": B(1200, 300, 560, 300, "An editbrain project", "its own bins and sequences,\nthe media copied into\nits library", D.RECORD),
        "arrow": A(724, 450, 1196, 450, "File, Convert an Avid project"),
        "read": Wd(440, 720, "only ever read:\nnothing written beside it", 30, D.WARN),
    },
    "window": {
        "title": H("The Convert window"),
        "project": field(200, "Avid project", "/mnt/nas/Avid Projects/MyFilm"),
        "media": field(300, "Its media", "every folder of Avid MediaFiles found near it"),
        "what": field(400, "Bring in", "Whole project    or    Chosen bins…"),
        "name": field(500, "Its name", "Feature, in Films"),
        "library": field(600, "Library", "fast-drive"),
        "ticks": field(700, "As files come in", "Transcribe     Find faces"),
        "buttons": (B(1050, 830, 200, 90, "Look", "", D.INFO, 30) + B(1290, 830, 200, 90, "Convert", "", D.OK, 30)),
    },
    "bins": {
        "title": H("Chosen bins bring what they need"),
        "chosen": B(160, 380, 460, 220, "Scene 12", "the bin you choose", D.SOURCE),
        "dailies": B(1100, 230, 560, 180, "Day 14 dailies", "its clips are kept here", D.INFO, 30) + A(624, 450, 1096, 320),
        "music": B(1100, 560, 560, 180, "Music", "a cue it uses", D.INFO, 30) + A(624, 530, 1096, 650),
        "whole": Wd(960, 900, "Each bin brings the bins its clips and sequences need, whole: nothing it uses is left behind.", 30, D.TEXT),
    },
    "look": {
        "title": H("Look, then Convert"),
        "look": B(160, 300, 600, 300, "Look", "reads what it would bring in:\nfiles, gigabytes, any missing,\nclips, sequences, bins", D.INFO),
        "convert": B(1160, 300, 600, 300, "Convert", "opens the new project and\nfills it in the background", D.OK) + A(764, 450, 1156, 450),
        "first": Wd(460, 720, "The first look reads every media\nfile's header; later ones only\nwhat changed.", 28, D.DIM),
        "status": Wd(1460, 720, "The status bar says how far.\nYou can watch the bins fill,\nand go on working.", 28, D.DIM),
    },
    "markers": {
        "title": H("What doesn't come over is marked"),
        "seq": (f'<rect x="160" y="420" width="1600" height="90" rx="10" fill="{D.RAISED}" stroke="{D.LINE_STRONG}" stroke-width="2"/>'
                + "".join(f'<rect x="{x}" y="430" width="{w}" height="70" rx="6" fill="{D.RECORD}" opacity="0.55"/>'
                          for x, w in ((170, 300), (480, 380), (870, 260), (1140, 340), (1490, 260)))),
        "red": (f'<polygon points="640,400 660,370 680,400" fill="#e05555"/>' + Wd(660, 600, "Red: a clip whose media\nis missing or offline", 30, D.TEXT)),
        "magenta": (f'<polygon points="1290,400 1310,370 1330,400" fill="#d04ad0"/>'
                    + Wd(1310, 600, "Magenta: an Avid effect editbrain\ndoesn't make, a transition, a graphic", 30, D.TEXT)),
        "kept": Wd(960, 820, "The item stays where it was, so the cut keeps its timing.", 30, D.DIM),
    },
    "report": {
        "title": H("The report"),
        "report": B(560, 280, 800, 340, "Converted", "what came over,\nwhat was left out and why,\neach marker's place", D.OK),
        "again": Wd(960, 760, "Converting again into the same project adds only what is missing, never anything twice.", 30, D.TEXT),
        "speed": Wd(960, 840, "Speed changes come over as speeds.", 30, D.DIM),
    },
}

LINES = [
    Scene("what"),
    Say("An Avid project can come into editbrain as a project of its own.", Show("title", "avid")),
    Say("Choose File, Convert an Avid project. Its bins, clips, subclips, groups and sequences come over, "
        "and its media is copied into an editbrain library.", Show("eb", "arrow")),
    Say("The Avid project and its media are only ever read. Nothing is written beside them.", Show("read")),
    Scene("window"),
    Say("In the window, choose the Avid project: the folder with its bins.", Show("title", "project")),
    Say("Every folder of Avid media files beside and above it is filled in as its media. Add or remove folders as you need.", Show("media")),
    Say("Bring in the whole project, or only the bins you choose.", Show("what")),
    Say("Give the new project its name and folder, and the media location its library goes in.", Show("name", "library")),
    Say("Tick Transcribe and Find faces, and every file is ready to search by its words and its people as it comes in.", Show("ticks")),
    Scene("bins"),
    Say("A bin you choose brings with it the bins its clips and sequences need.", Show("title", "chosen", "dailies", "music")),
    Say("Each of those comes whole, so nothing the bin uses is left behind.", Show("whole")),
    Scene("look"),
    Say("Look reads what the conversion would bring in, and says what it takes: the files, how many gigabytes, and any missing.", Show("title", "look")),
    Say("The first look at a set of media folders reads every file's header, which takes a while. Later looks only check what changed.", Show("first")),
    Say("Convert opens the new project and fills it in the background. The status bar says how far, and you can watch the bins fill.",
        Show("convert", "status")),
    Scene("markers"),
    Say("Each place something couldn't come over has a marker in the sequence.", Show("title", "seq")),
    Say("Red is a clip whose media is missing or offline.", Show("red")),
    Say("Magenta is an Avid effect editbrain doesn't make, a transition it couldn't make, or a graphic.", Show("magenta")),
    Say("The item stays where it was, so the cut keeps its timing.", Show("kept")),
    Scene("report"),
    Say("At the end, editbrain offers the report: what came over, and what was left out, and why.", Show("title", "report")),
    Say("Converting again into the same project adds only what's missing, never anything twice.", Show("again", "speed")),
]
