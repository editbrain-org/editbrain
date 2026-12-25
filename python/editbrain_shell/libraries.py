"""Libraries: the commands on a library given by id (the Project media tab's for the
project's own, the Projects and libraries window's for one no project uses), each one
engine command; and the words the media tool and these share for a library and its use.
docs/projects-and-media.md."""

import os

from PySide6 import QtWidgets

from editbrain import text as TX
from .actions import action


def size_text(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def when_text(t):
    if not t:
        return ""
    lt, now = time.localtime(t), time.localtime()
    return time.strftime("%H:%M" if lt[:3] == now[:3] else "%d %b %Y %H:%M", lt)


class TypedDialog(QtWidgets.QDialog):
    """A careful delete's question: what goes and what stays, and a name to type before
    the button works."""

    def __init__(self, parent, title, text, name, button):
        super().__init__(parent)
        self.want = name
        self.setWindowTitle(title)
        lay = QtWidgets.QVBoxLayout(self)
        t = QtWidgets.QLabel(text)
        t.setWordWrap(True)
        lay.addWidget(t)
        lay.addWidget(QtWidgets.QLabel(TX.tr("Type its name, {name}, to delete it:", name=name)))
        self.name = QtWidgets.QLineEdit()
        self.name.textChanged.connect(lambda s: self.ok.setEnabled(s == self.want))
        lay.addWidget(self.name)
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok = box.addButton(button, QtWidgets.QDialogButtonBox.ButtonRole.DestructiveRole)
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)


def library_label(lib, name=None, used=None):
    """A library's line on the Project media tab: its folder's name (or `name`), then the project
    it is for when that project is found, else that none found uses it, naming the one it
    was made for. `used`: its users when it is in parts (every part's)."""
    if lib.get("stock"):
        # A stock library is no project's own: said so, with the projects it goes with.
        name = name or lib.get("name") or os.path.basename(lib["path"].rstrip("/"))
        goes = sorted({os.path.splitext(os.path.basename(p.rstrip("/")))[0] for p in lib.get("projects") or []}, key=str.lower)
        return TX.tr("{name}  (stock library: with {projects})", name=name, projects=", ".join(goes)) if goes else TX.tr("{name}  (stock library)", name=name)
    name = name or os.path.basename(lib["path"].rstrip("/"))
    made = lib["project"]["name"] if lib["project"] else None
    used = lib.get("used_by") if used is None else used
    if used is None:
        return TX.tr("{name}  (for {project})", name=name, project=made) if made else name
    own = next((u["name"] for u in used if u["own"]), None)
    others = sorted({u["name"] for u in used if not u["own"]})
    if own is not None:
        return TX.tr("{name}  (for {project})", name=name, project=own)
    if others:
        return (TX.tr("{name}  (made for {made}, used by {projects})", name=name, made=made, projects=", ".join(others)) if made
                else TX.tr("{name}  (used by {projects})", name=name, projects=", ".join(others)))
    if made and name != made:
        return TX.tr("{name}  (no project found: made for {made})", name=name, made=made)
    return TX.tr("{name}  (no project found)", name=name)


def use_text(uses):
    """Where a file is used: each project, with the sequences it is cut into and the bins
    holding it, each kind named ("Film — Sequences: Reel 1 · Bins: Dailies")."""
    out = []
    for u in uses:
        parts = [f"{kind}: {', '.join(names)}" for kind, names in ((TX.tr("Sequences"), u["sequences"]), (TX.tr("Bins"), u["bins"])) if names]
        if parts:
            out.append(f"{u['name']} — {' · '.join(parts)}")
    return "; ".join(out)




@action("media.gather", "Gather this project's media into its library")
def gather(ctx):
    """Have the open project play all its media from its own library: each file it uses
    from another library (left there by an earlier ingest) is relinked to the same file in
    its own, ingested into it first if it is not there. Each relink is an undo step; the
    other library is left as it is, to delete once nothing uses it. Files whose source is
    gone stay where they are, and are named."""
    from .ingest_again import ask_resume
    e = ctx.engine
    plan = e.gather_media(dry_run=True)
    if not plan["files"]:
        ctx.shell.say(TX.tr("All of this project's media is in its own library"))
        return None
    got = e.gather_media(resume=bool(plan["ingest"]) and ask_resume(_Asking(ctx)))
    relinked, missing = got["relinked"], got["missing"]
    said = [TX.trn("{n} file now played from this project's library", "{n} files now played from this project's library", relinked)] if relinked else []
    if got["ingesting"]:
        n = len(got["ingesting"])
        said.append(TX.tr("{files} being ingested into it, played from it once in", files=n))
    if missing:
        said.append(TX.tr("not found, left where they are: {files} and more", files=", ".join(missing[:3])) if len(missing) > 3 else TX.tr("not found, left where they are: {files}", files=", ".join(missing[:3])))
    ctx.shell.say("; ".join(said) or TX.tr("Nothing to gather"))
    return got


@action("library.rename_folders", "Rename a library's folders to match…")
def rename_folders(ctx, library, sure=False):
    """`library`'s folders (an id) renamed as parts are named now (<project>_<id>_<machine>,
    then _part2 and on): after renaming its project, or for a library from before. Says
    what it would do and asks first (sure: no question). Only the parts this machine
    writes; another machine's are renamed there. Nothing that uses it changes."""
    e = ctx.engine
    plan = e.rename_library_folders(library, dry_run=True)
    base = lambda p: os.path.basename(p.rstrip("/"))  # noqa: E731
    todo = [r for r in plan if r["state"] == "renamed"]
    rest = [f"{base(r['from'])}: {r['note']}" for r in plan if r["state"] in ("later", "offline")]
    if not todo:
        ctx.shell.say(TX.tr("Its folders are named to match already ({rest})", rest="; ".join(rest)) if rest else TX.tr("Its folders are named to match already"))
        return []
    text = TX.tr("Rename:") + "\n" + "\n".join(f"{base(r['from'])}  →  {base(r['to'])}" for r in todo)
    if rest:
        text += "\n\n" + TX.tr("Left as they are:") + "\n" + "\n".join(rest)
    if not sure and ctx.shell.ask(text, {"rename": TX.tr("Rename them") if len(todo) > 1 else TX.tr("Rename it")}) != "rename":
        return None
    done = e.rename_library_folders(library)
    n = sum(r["state"] == "renamed" for r in done)
    ctx.shell.say(TX.trn("Renamed {n} folder", "Renamed {n} folders", n))
    return done


class _Asking:
    """An action's context as ingest_again's questions take it (engine and ask)."""

    def __init__(self, ctx):
        self.engine, self.ask = ctx.engine, ctx.shell.ask
