"""Careful deletes: media files, and a project with its media, into the Trash.

Only the copies ingest made ever go: an original used in place is never deleted from
here, and a copy's camera original stays where it is. Deleting media is refused for a
file cut into any project's sequence, and asks first, naming the bins whose clips go
offline, for one held in bins. Deleting a project with its media shows what goes and
what stays, keeps files other projects use unless ticked and the rendered files unless
unticked, and wants the project's name typed. The engine does the work (TrashMedia,
TrashProject) and puts a manifest of every move in the Trash."""

import os

from PySide6 import QtWidgets

from editbrain import text as TX
from . import projects as P
from .actions import action


def size_text(n):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def chosen_media(ctx):
    """The files chosen on the Project media tab the command was run from."""
    from . import project_media as PM
    tab = PM.tab(ctx)
    keys = tab.chosen_keys() if tab is not None else []
    if not keys:
        raise RuntimeError(TX.tr("choose files on the Project media tab"))
    return keys


@action("media.trash", "Move media to the Trash…")
def trash_media(ctx, keys=None, sure=False):
    """The chosen files on the Project media tab (or `keys`) into the Trash: only copies ingest
    made, never an original used in place, and none cut into a sequence. Files in bins
    are asked about first, naming the bins whose clips go offline (sure: no question)."""
    keys = keys or chosen_media(ctx)
    e = ctx.engine
    plan = e.trash_media(keys, dry_run=True)
    blocked = [r["refused"] for r in plan if r["refused"] and not (r["bins"] and not r["sequences"] and not r["in_place"])]
    if blocked:
        raise RuntimeError("; ".join(blocked))
    # Each clip by its name, with the bins holding it and their project.
    bins = sorted(TX.trn("{name}: the bin {bins} ({project})", "{name}: the bins {bins} ({project})", len(b["bins"]),
                         name=r.get("name") or os.path.basename(r["path"]), bins=", ".join(b["bins"]), project=b["name"])
                  for r in plan for b in r["bins"])
    total = sum(r["bytes"] for r in plan)
    n = len(plan)
    text = TX.trn("Move {n} file ({size}) to the Trash? They are copies ingest made; the originals stay where they are.",
                  "Move {n} files ({size}) to the Trash? They are copies ingest made; the originals stay where they are.", n, size=size_text(total))
    if bins:
        text += "\n\n" + TX.tr("Clips in these bins go offline:") + "\n" + "\n".join(bins)
    text += "\n\n" + TX.tr("Put back from the Trash, a file is not found again: ingest it again.")
    if not sure and ctx.shell.ask(text, {"trash": TX.tr("Move to Trash")}) != "trash":
        return None
    done = e.trash_media(keys, bins_ok=bool(bins))
    ctx.shell.say(TX.trn("{n} file in the Trash", "{n} files in the Trash", n))
    from . import project_media as PM
    PM.refresh(ctx.shell)
    return done


class DeleteDialog(QtWidgets.QDialog):
    """What deleting a project with its media does, from the engine's dry run: what goes,
    what stays and why, the files other projects use (kept unless ticked), the rendered
    files (kept unless unticked), and the project's name to type."""

    def __init__(self, parent, plan):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle(TX.tr("Delete {name} and its media", name=plan['name']))
        lay = QtWidgets.QVBoxLayout(self)
        files = plan["files"]
        go = [f for f in files if f["action"] == "trash" and not f["rendered"]]
        kept = [f for f in files if f["action"] == "keep original"]
        missing = [f for f in files if f["action"] == "missing"]
        self.shared = [f for f in files if f["action"] == "keep shared"]
        self.renders = [f for f in files if f["rendered"] and f["action"] in ("trash", "keep render")]
        head = QtWidgets.QLabel(
            TX.trn("<b>{name}</b>: {n} sequence, {clips} clips, {bins} bins", "<b>{name}</b>: {n} sequences, {clips} clips, {bins} bins", plan["sequences"],
                   name=plan["name"], clips=plan["clips"], bins=plan["bins"])
            + "<br>" + TX.trn("Goes to the Trash: the project file and {n} copy ingest made ({size})", "Goes to the Trash: the project file and {n} copies ingest made ({size})", len(go),
                              size=size_text(sum(f["bytes"] for f in go)))
            + "<br>" + (TX.trn("Stays: {n} original used in place, and every copy's camera original", "Stays: {n} originals used in place, and every copy's camera original", len(kept)) if kept
                        else TX.tr("Stays: every copy's camera original"))
            + ("<br>" + TX.trn("Not found: {n} file", "Not found: {n} files", len(missing)) if missing else ""))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.ticks = {}
        if self.shared:
            lay.addWidget(QtWidgets.QLabel(TX.tr("Also used by other projects: kept unless ticked")))
            for f in self.shared:
                who = "; ".join(f"{o['name']} ({'cut in' if o['sequences'] else 'bins only'})" for o in f["others"])
                t = QtWidgets.QCheckBox(f"{os.path.basename(f['path'])}: {who}")
                self.ticks[f["key"]] = t
                lay.addWidget(t)
        self.keep_renders = QtWidgets.QCheckBox(TX.tr("Keep the rendered files ({n})", n=len(self.renders)))
        self.keep_renders.setChecked(True)
        self.keep_renders.setToolTip("\n".join(f["source"] if not f["in_place"] else f["path"] for f in self.renders))
        self.keep_renders.setVisible(bool(self.renders))
        lay.addWidget(self.keep_renders)
        lay.addWidget(QtWidgets.QLabel(TX.tr("Type the project's name, {name}, to delete it:", name=plan['name'])))
        self.name = QtWidgets.QLineEdit()
        self.name.textChanged.connect(self.enable)
        lay.addWidget(self.name)
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok = box.addButton(TX.tr("Move all to Trash"), QtWidgets.QDialogButtonBox.ButtonRole.DestructiveRole)
        self.ok.clicked.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.enable()

    def enable(self):
        self.ok.setEnabled(self.name.text() == self.plan["name"])

    def values(self):
        """(name typed, shared keys ticked, trash_renders)."""
        return self.name.text(), [k for k, t in self.ticks.items() if t.isChecked()], not self.keep_renders.isChecked()


@action("project.trash_with_media", "Delete project with its media…")
def trash_with_media(ctx, path=None, name=None, shared=None, trash_renders=None):
    """A closed project (the one chosen in the Projects and libraries window) and the copies ingest made
    of its media into the Trash, the project file last, with a manifest. Originals used
    in place and copies' camera originals stay; files other projects use stay unless
    their keys are in `shared`; rendered files stay unless trash_renders. Given no
    name, a dialog shows it all and asks for the project's name to be typed."""
    path = path or P.chosen(ctx)
    e = ctx.engine
    if e.project(header=True).get("path") == path:
        raise RuntimeError(TX.tr("{name} is open: close it first", name=P.name_of(path)))
    if name is None:
        d = DeleteDialog(ctx.shell.windows[0], e.trash_project(path, with_media=True, dry_run=True))
        if not d.exec():
            return None
        name, shared, trash_renders = d.values()
    done = e.trash_project(path, with_media=True, name=name, shared=shared or (), trash_renders=bool(trash_renders))
    moved = sum(1 for f in done["files"] if f["action"] == "trash")
    ctx.shell.say(TX.trn("{name} and {n} file are in the Trash", "{name} and {n} files are in the Trash", moved, name=P.name_of(path)))
    ctx.shell.projects_changed()
    return done

