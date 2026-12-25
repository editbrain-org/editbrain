"""Projects: new, open, close, save now, save as, duplicate, rename and move to the Trash,
as actions any key, menu or script runs. Each does its work through the engine's
project commands; given what it needs (a name, a folder, a path) it asks nothing, else
it asks with a dialog. The project an action is about is its `path`, else the open one.

A project's file is <folder>/<name>.ebp. The folders projects are kept in are this
machine's project folders (SetProjectFolder); the Projects and libraries window lists
what is in them, and the projects opened lately from anywhere else."""

import contextlib
import os

from PySide6 import QtWidgets

from editbrain import text as TX
from .actions import action

EXT = ".ebp"
STARTUP = "shell.startup"  # with no project open at start: "last" (reopen it) or "projects" (the Projects and libraries window)


def file_for(folder, name):
    """The project file for a typed name; the engine refuses a name other systems would
    (CheckFileName says why as it is typed)."""
    name = name.strip()
    if not name:
        raise RuntimeError(TX.tr("a project's name can't be empty"))
    return os.path.join(folder, name if name.endswith(EXT) else name + EXT)


def name_of(path):
    return os.path.basename(path)[: -len(EXT)] if path.endswith(EXT) else os.path.basename(path)


def chosen(ctx):
    """The project an action is about when it is given none: the open project."""
    p = ctx.engine.project(header=True)
    if not p.get("open"):
        raise RuntimeError(TX.tr("no project is open: choose one in the Projects and libraries window"))
    return p["path"]


def folders(ctx):
    return ctx.engine.projects()["folders"]


def ask_name(ctx, title, label, text=""):
    """A name typed for a file: as it is typed the engine says whether every system takes
    it (CheckFileName), the reason shown and OK held back until it does."""
    d = QtWidgets.QInputDialog(ctx.shell.windows[0])
    d.setWindowTitle(title)
    d.setLabelText(label)
    d.setTextValue(text)

    def typed(t):
        why = ctx.engine.check_file_name(t)["refused"] if t.strip() else ""
        d.setLabelText(f"{label}\n{why[:1].upper() + why[1:]}." if why else label)
        ok = d.findChild(QtWidgets.QDialogButtonBox)
        if ok is not None:
            ok.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(bool(t.strip()) and not why)
    d.textValueChanged.connect(typed)
    typed(text)
    if d.exec() != QtWidgets.QDialog.Accepted:
        return None
    return d.textValue()


ANOTHER = TX.tr_later("Another folder…")  # the last choice among the project folders: one of your own


def new_folder(ctx, title, start=""):
    """A folder of one's own chosen and made a project folder; its path, or None. One the
    engine refuses (a project's own Bins folder) is said why, and nothing is kept."""
    from . import choosers as CH
    d = CH.folder(ctx, TX.tr("{title}: a folder to keep projects in", title=title), start or os.path.expanduser("~"))
    if not d:
        return None
    fs = folders(ctx)
    have = next((p for p in fs.values() if os.path.abspath(p) == os.path.abspath(d)), None)
    if have:
        return have
    name = "".join(c if c.isalnum() or c in "-_." else "-" for c in os.path.basename(d.rstrip("/")) or "projects")
    base, n = name, 2
    while name in fs:  # another folder of the same name, elsewhere
        name, n = f"{base}-{n}", n + 1
    ctx.engine.set_project_folder(name, d)
    ctx.shell.say(TX.tr("{d} is a project folder now ({name})", d=d, name=name))
    return d


def ask_folder(ctx, title, start=""):
    """A project folder by its name, or another folder of one's own (made a project
    folder): with none yet, that is asked for at once; with one or more, the list ends
    with Another folder…, so there is always a way to a folder of one's own."""
    fs = folders(ctx)
    if not fs:
        return new_folder(ctx, title, start)
    names = sorted(fs)
    there = next((n for n, p in fs.items() if start and os.path.abspath(start) == os.path.abspath(p)), names[0])
    n, ok = QtWidgets.QInputDialog.getItem(ctx.shell.windows[0], title, TX.tr("Project folder:"), names + [TX.tr(ANOTHER)], names.index(there), False)
    if not ok:
        return None
    return new_folder(ctx, title, start or fs[there]) if n == TX.tr(ANOTHER) else fs[n]


def opened(ctx, path):
    """After a project opens: the Edit page, and the window says which (and whether it is
    open read-only, someone else holding it)."""
    ctx.shell.project_changed()
    lock = ctx.engine.status().project_lock
    if lock.read_only and not lock.free:
        ctx.shell.say(TX.tr("{name} is open read-only: on {machine} ({user}) too", name=name_of(path), machine=lock.machine, user=lock.user))
    else:
        ctx.shell.say(TX.tr("{name} is open", name=name_of(path)))


@action("project.window", "Projects and libraries…")
def window(ctx):
    """The Projects and libraries window: every project in the project folders and those
    opened lately, each with its library and what it shares, and the libraries no project
    uses (projects_window.py)."""
    from . import projects_window
    projects_window.open_window(ctx.shell)


@action("media.ingest", "Ingest media…")
def ingest_media(ctx, paths=None):
    """Ingest files or folders into the bin used last (`paths`, else chosen in a dialog),
    as Bin ▸ Ingest files into the bin… does: each a clip there once it is in."""
    sh = ctx.shell
    h = sh.widgets.get(sh.last_focused.get("bin")) or next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)
    if h is None or h.instance is None:
        raise RuntimeError(TX.tr("open a bin first: what is ingested becomes clips in a bin"))
    return h.instance.ingest(paths=paths)


@action("project.new", "New project…")
def new(ctx, name=None, folder=None):
    """A new, empty project, opened. name: its name; folder: where (a project folder's
    path or name; the first project folder if left out)."""
    fs = folders(ctx)
    if folder in fs:
        folder = fs[folder]
    if name is None:
        name = ask_name(ctx, TX.tr("New project"), TX.tr("Name:"))
        if not name:
            return
    if folder is None:
        folder = ask_folder(ctx, TX.tr("New project"))
        if not folder:
            return
    path = file_for(folder, name)
    if os.path.exists(path):
        raise RuntimeError(TX.tr("there is already a project called {name} in {folder}", name=name_of(path), folder=folder))
    with opening(ctx.shell, path):
        ctx.engine.open_project(path)
        opened(ctx, path)
    # A new production says which AI it allows (docs/ai-policy.md).
    from editbrain_shell import ai_policy_ui
    ai_policy_ui.ask_new(ctx)


@action("project.open", "Open project")
def open_(ctx, path=None, name=None):
    """Open a project (path: its file). Given none, the Projects and libraries window
    shows, to choose one there. A backup kept from before bins (\"MyFilm (before bins)\")
    is never opened itself: it is copied as a project of its own first, under a name asked
    for (name: that name), and that is opened."""
    if path is None:
        return window(ctx)
    if ctx.engine.project(header=True).get("path") == path:
        ctx.shell.project_changed()
        return
    if not os.path.isfile(path):
        raise RuntimeError(TX.tr("no project at {path}", path=path))
    of = next((p.get("backup_of") for p in ctx.engine.projects()["projects"] if p["path"] == path), None)
    if of:
        if name is None:
            name = ask_name(ctx, TX.tr("Open a backup"), TX.tr("{backup} is the copy of {project} kept from before it was split into bins.\n"
                                   "To open it, it is copied as a project of its own. Its name:", backup=name_of(path), project=of), f"{of} (restored)")
            if not name:
                return
        to = file_for(os.path.dirname(path), name)
        if os.path.exists(to):
            raise RuntimeError(TX.tr("there is already a project called {name} there", name=name_of(to)))
        with opening(ctx.shell, to):
            ctx.engine.restore_backup(path, to, open=True)
            opened(ctx, to)
        return
    with opening(ctx.shell, path):
        ctx.engine.open_project(path)
        opened(ctx, path)


@contextlib.contextmanager
def opening(shell, path):
    """While a project opens, the busy notice (busy_notice.py) says "Opening <name>…".
    Opened, it goes on saying so until the shell has been free for a moment (the
    watchdog's FREE_S): a big project's engine settles for some seconds after the open,
    checking its renders and transcripts, and the shell waits on it meanwhile."""
    shell.doing = TX.tr("Opening {name}…", name=name_of(path))
    shell.doing_till_free = False
    try:
        yield
    except BaseException:
        shell.doing = None
        raise
    shell.doing_till_free = True


@action("project.close", "Close project")
def close(ctx):
    """Close the open project: everything in it is in its file already. The Projects and
    libraries window shows, to choose another."""
    p = ctx.engine.project(header=True)
    if not p.get("open"):
        return
    ctx.engine.close_project()
    ctx.shell.project_changed()
    ctx.shell.show_projects()
    ctx.shell.say(TX.tr("{name} is closed", name=name_of(p['path'])))


@action("project.save", "Save now")
def save(ctx):
    """Every edit is in the file as it is made; this folds the file's log in and syncs it
    to the drive, so the file alone holds the project: before taking a drive away, or
    copying the project by other means."""
    ctx.engine.save_project()
    ctx.shell.say(f"{name_of(ctx.engine.project(header=True)['path'])} saved")


@action("project.save_as", "Save project as…")
def save_as(ctx, name=None, folder=None):
    """A copy of the open project, under a new name, which becomes the open one; the
    original stays as it was."""
    p = ctx.engine.project(header=True)
    if not p.get("open"):
        raise RuntimeError(TX.tr("no project is open"))
    here = os.path.dirname(p["path"])
    fs = folders(ctx)
    if folder in fs:
        folder = fs[folder]
    if name is None:
        name = ask_name(ctx, TX.tr("Save project as"), TX.tr("Name:"), f"{name_of(p['path'])} copy")
        if not name:
            return
    path = file_for(folder or here, name)
    ctx.engine.save_project_as(path)
    ctx.shell.project_path = path  # a copy, every id the same: its bins stay open
    opened(ctx, path)


@action("project.duplicate", "Duplicate project…")
def duplicate(ctx, path=None, name=None):
    """A copy of a project beside it (path: the project; else the one chosen, or the open
    one), left closed."""
    path = path or chosen(ctx)
    if name is None:
        name = ask_name(ctx, TX.tr("Duplicate project"), TX.tr("Name of the copy:"), f"{name_of(path)} copy")
        if not name:
            return
    to = file_for(os.path.dirname(path), name)
    ctx.engine.copy_project(path, to)
    ctx.shell.say(TX.tr("{name} made, a copy of {project}", name=name_of(to), project=name_of(path)))
    ctx.shell.projects_changed()


@action("project.rename", "Rename project…")
def rename(ctx, path=None, name=None):
    """Rename a project (path: the project; else the one chosen, or the open one). The
    open one stays open."""
    path = path or chosen(ctx)
    if name is None:
        name = ask_name(ctx, TX.tr("Rename project"), TX.tr("Name:"), name_of(path))
        if not name or name == name_of(path):
            return
    to = file_for(os.path.dirname(path), name)
    ctx.engine.rename_project(path, to)
    ctx.shell.say(f"{name_of(path)} is {name_of(to)} now")
    if ctx.shell.project_path == path:
        ctx.shell.project_path = to  # the same project moved: its bins stay open
        ctx.shell.project_changed(show_edit=False)
    else:
        ctx.shell.projects_changed()


@action("project.trash", "Move project to the Trash…")
def trash(ctx, path=None, sure=False):
    """A closed project's file into the Trash, after asking (sure: without asking). Its
    media stays where it is. Returns what the engine said (where each thing went:
    "trashed"), or None if not asked to go on."""
    path = path or chosen(ctx)
    if ctx.engine.project(header=True).get("path") == path:
        raise RuntimeError(TX.tr("{name} is open: close it first", name=name_of(path)))
    if not sure and ctx.shell.ask(TX.tr("Move {name} to the Trash? Its media stays where it is; the project can be put back from the Trash.", name=name_of(path)),
                                  {"trash": TX.tr("Move to Trash")}) != "trash":
        return
    said = ctx.engine.trash_project(path)
    ctx.shell.say(TX.tr("{name} is in the Trash", name=name_of(path)))
    ctx.shell.projects_changed()
    return said


@action("project.add_folder", "Add a project folder…")
def add_folder(ctx, name=None, path=None):
    """A folder to keep projects in, by a name of its own (letters, digits, - _ .)."""
    if path is None:
        from . import choosers as CH
        path = CH.folder(ctx, TX.tr("A folder to keep projects in"), os.path.expanduser("~"))
        if not path:
            return
    if name is None:
        guess = "".join(c if c.isalnum() or c in "-_." else "-" for c in os.path.basename(path.rstrip("/")) or "projects")
        name = ask_name(ctx, TX.tr("Project folder"), TX.tr("Its name:"), guess)
        if not name:
            return
    ctx.engine.set_project_folder(name, path)
    ctx.shell.projects_changed()


@action("project.remove_folder", "Stop listing a project folder")
def remove_folder(ctx, name):
    """The folder is no longer a project folder; nothing in it is touched."""
    ctx.engine.set_project_folder(name, "")
    ctx.shell.projects_changed()
