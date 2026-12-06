"""Setting up: where projects and media go on this machine. Project folders, media
locations, the storage table, a new project, and its library made at the first ingest
(help: task/ingesting, Where media lives; task/projects)."""

from . import Answer, Click, Drag, Engine, Fill, Key, Press, Run, Say, Wait, With

ORDER = 0
TITLE = "Setting up: where projects and media go"
HELP = "task/ingesting"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = None
# The Projects window wide enough for its Media tab's buttons; the project folder a run before added, not listed yet.
SETUP = [Drag("divider", ("bin", 0), ("bin", 560)), Run("project.remove_folder", {"name": "Films"})]
CLEAR = ["~/editbrain-tutorials/demo/Films/MyFilm.ebp"]  # the project it makes, if a run before left it
NEEDS = [
    "The folder choosers aren't shown (a chooser lists the folders of whoever records): the folder is given, "
    "and the menus and the boxes asking for a name are shown.",
]

LINES = [
    Say("Before you start cutting, tell editbrain where things go on this machine. There are two places: where projects are kept, and where media goes."),
    Say("Projects live in project folders. Open the Projects window with Control O.", Key("ctrl+o"), after=1.0),
    Say("To add one, choose File, then Add a project folder, and pick a folder. Give it a short name.",
        With(Run("project.add_folder", {"path": "~/editbrain-tutorials/demo/Films"}), Fill("dialog", "Its name", "Films"), Press("dialog", "OK")), after=1.2),
    Say("The Projects window lists every project in your project folders, grouped by folder."),
    Say("Media goes in media locations: folders on your drives, usually the biggest and fastest ones. "
        "On the Media tab, choose Media locations, then Add a media location.",
        Click("panel:projects", "Media"), Click("panel:projects", "Media locations", menu=("Add a media location",), point=True),
        Engine("set_media_location", {"name": "fast-drive", "path": "~/editbrain-tutorials/demo/media"},
               caption="Media locations  ·  Add a media location…"), after=1.2),
    Say("Settings, under Media and ingest, has the storage table: the media locations in the order ingest fills them, "
        "each keeping some room free on its drive.",
        Run("shell.settings", {"area": "Media and ingest"}), Wait(2.5)),
    Say("When one drive is full, ingest carries on in the next, by itself.", after=0.8),
    Say("Now make a project. Choose New project, give it a name, and pick its folder.",
        Answer("services", "This machine and services"),
        With(Run("project.new", {"folder": "Films"}), Fill("dialog", "Name", "MyFilm"), Press("dialog", "OK")), after=1.5),
    Say("A new project asks which AI the production allows. You can change that later, from the AI menu."),
    Say("The project's media goes into its own library, made in a media location the first time you bring media in."),
    Say("A project finds its media by its library, never by a path, so it finds it again when a drive is mounted somewhere else."),
    Say("Don't move or rename files in a library by hand. The Media tab moves them, and keeps every project linked."),
    Say("That's it. Next, bring in your media and make your first cut."),
]
