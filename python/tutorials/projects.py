"""Projects: save now, the Projects window, duplicate, rename, the Trash, save as, open
(docs/tutorials.md; help: task/projects). Project folders and a new project are Setting
up's (setting_up.py); working together is Shared projects' (shared_projects.py)."""

import os

from . import Answer, Key, OpenBin, Run, SCENE16, Say, Wait

ORDER = 21
TITLE = "Projects"
HELP = "task/projects"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

HOME = os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials")
FOLDER = os.path.join(HOME, "projects")
THIS = os.path.join(FOLDER, "projects.ebp")  # the runner's project for this tutorial (named after the module)
COPY = os.path.join(FOLDER, "Scene 16 copy.ebp")
OLD = os.path.join(FOLDER, "Scene 16 old cut.ebp")
V2 = os.path.join(FOLDER, "Scene 16 v2.ebp")
CLEAR = [COPY, OLD, V2]  # removed by the runner before a run, if a run stopped part way left them

# The runner's projects folder listed in the Projects window, so the copies show there.
SETUP = [Run("project.add_folder", {"name": "Tutorials", "path": FOLDER})]
NEEDS = [
    "The open project is the runner's, named after the module (projects): the copies are named Scene 16.",
    "The two copies made go to the desktop Trash at the end of each run (Move project to the Trash); any a run stopped "
    "part way left are removed before the next (CLEAR).",
    "Duplicate, Rename and Save as are run with their names (the name boxes are skipped: the runner can't type into them yet).",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll keep, copy and open projects."),
    Say("A project is its file and the folder beside it, holding its bins, clips, sequences and every edit. "
        "Each edit is written as you make it, so there is nothing to lose."),
    Say("Control S, Save now, also folds the file and makes sure it is on the drive.", Key("ctrl+s"), after=1.0),
    Say("Control O shows the Projects window, over the bins. It lists the projects in your project folders, "
        "and those opened lately. The open one is in bold.", Key("ctrl+o"), after=1.0),
    Say("Control D duplicates the chosen project: a copy beside it, under a new name, left closed.",
        Run("project.duplicate", {"path": THIS, "name": "Scene 16 copy"}), after=1.2),
    Say("F2 renames it.", Run("project.rename", {"path": COPY, "name": "Scene 16 old cut"}), after=1.0),
    Say("Delete moves a project to the Trash, after asking. Its media stays where it is, and the project can be put back from the Trash.",
        Answer("trash", "Move to Trash"), Run("project.trash", {"path": OLD}), after=1.0),
    Say("Shift Delete deletes a project with its media. It shows what goes and what stays first, "
        "and you type the project's name to go ahead."),
    Say("Save as is different. Control Shift S saves the open project as a copy, and you carry on in the copy. "
        "The original stays as it was.",
        Run("project.save_as", {"name": "Scene 16 v2"}), Wait(1.0), Key("ctrl+o"), after=1.2),
    Say("To open another project, choose it and press Enter, or double-click it. Every edit is in its file already, so nothing is asked.",
        Run("project.open", {"path": THIS}), after=1.0),
    Say("Open a bin, and carry on where you were.", OpenBin("Scene 16"), after=1.0),
    Say("The copy you saved as can go to the Trash the same way, once it's closed.",
        Key("ctrl+o"), Answer("trash", "Move to Trash"), Run("project.trash", {"path": V2}), after=1.0),
    Say("At start, editbrain opens the last project again. That's projects."),
]
