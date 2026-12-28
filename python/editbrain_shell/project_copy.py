"""Copy project and media…, Copy project without media…: the open project copied to
another drive (the engine's CopyProjectOut), to take it elsewhere and bring it back, or
to move it there for good.

One window asks where it goes and which the copy is: a travel project (it goes out and
comes back: away, a sequence is versioned up the first time it is changed, so nothing at
home is overwritten when it returns) or a replacement (the project from then on). It says
what the copy takes before anything is copied: the files, their size, the room there,
about how long (a short copy timed between the two), and any files not connected now.
With media the copy runs in the background, the activity indicator saying how far.

The copy is the same project and the same libraries, by the same ids, so its cuts find
their media in either place with nothing relinked (docs/engine.md, A library in two
places).

Bring project back…: a travel copy's work put into the project at home (the engine's
BringProjectBack). The window reads the copy and says what would come before anything
changes; brought, it is one undo step.
"""

import os
import threading

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from . import controls as C
from .actions import action

KINDS = [("travel", TX.tr_later("A travel project")), ("replacement", TX.tr_later("A replacement project"))]
TAKES = [("all", TX.tr_later("All of it")), ("used", TX.tr_later("Only what the sequences use"))]
HANDLES = 24  # frames kept each side of what is used, unless another number is given
SAID = {"travel": TX.tr_later("It goes out and comes back. Away, a sequence is given its next version's name the first time it is changed, so what was left at home is never written over."),
        "replacement": TX.tr_later("The project moves there for good: the copy is the project from now on, and behaves as any other.")}


def size_text(n):
    for unit, by in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if n >= by:
            return f"{n / by:,.1f} {unit}"
    return f"{n / 1e3:,.0f} KB"


def time_text(seconds):
    if seconds >= 5400:
        return TX.trn("about {n} hour", "about {n} hours", int(f"{seconds / 3600:.0f}"))
    mins = max(1, round(seconds / 60))
    return TX.trn("about {n} minute", "about {n} minutes", mins)


class CopyBox(QtWidgets.QDialog):
    """Where the open project is copied, and which the copy is; what it takes said first."""

    def __init__(self, ctx, media, to="", kind="travel", used=False, handles=HANDLES, renders=False):
        super().__init__(QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0])
        self.ctx, self.media = ctx, media
        self.plan = None  # the engine's dry run for the folder and kind shown
        self.rates = {}  # (a file to copy, the folder) -> MB/s, None while timed
        t = ctx.theme
        self.setWindowTitle(TX.tr("Copy project and media") if media else TX.tr("Copy project without media"))
        lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_5"))
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(t.size("space_4")))
        form = QtWidgets.QFormLayout()
        form.setSpacing(int(t.size("space_3")))
        row = QtWidgets.QHBoxLayout()
        self.to = QtWidgets.QLineEdit(to)
        self.to.setPlaceholderText(TX.tr("A folder on the drive it goes to"))
        self.to.setMinimumWidth(int(t.size("space_5")) * 20)
        self.to.textChanged.connect(lambda _t: self.look())
        row.addWidget(self.to, 1)
        row.addWidget(C.Button(ctx, TX.tr("Choose…"), on_click=self.choose, key=False))
        form.addRow(TX.tr("To"), row)
        self.kind = C.Segmented(ctx, [(k, TX.tr(t)) for k, t in KINDS], kind, lambda _k: self.look())
        held = QtWidgets.QHBoxLayout()
        held.addWidget(self.kind)
        held.addStretch(1)
        form.addRow(TX.tr("This copy is"), held)
        # With media: all of it, or only what the sequences use, with handles.
        self.takes = C.Segmented(ctx, [(k, TX.tr(t)) for k, t in TAKES], "used" if used else "all", lambda _k: self.look())
        self.handles = C.NumberField(ctx, handles, lo=0, hi=1000, unit="frames", on_change=lambda _v, final: final and self.look(), width=int(t.size("space_5")) * 5)
        self.handles_label = QtWidgets.QLabel(TX.tr("Handles"))
        C.dim(self.handles_label)
        if media:
            took = QtWidgets.QHBoxLayout()
            took.setSpacing(int(t.size("space_3")))
            took.addWidget(self.takes)
            took.addSpacing(int(t.size("space_3")))
            took.addWidget(self.handles_label)
            took.addWidget(self.handles)
            took.addStretch(1)
            form.addRow(TX.tr("Media"), took)
        # A travel copy's timeline renders: left behind unless asked for.
        self.renders = C.Toggle(ctx, TX.tr("Take the timeline renders too"), renders, lambda _on: self.look())
        if media:
            form.addRow(TX.tr("Renders"), self.renders)
        # Each wrapped line a row of its own, as wide as the window: a wrapped label
        # beside another control is given one line's height, and the rest is cut off.
        self.kind_said = QtWidgets.QLabel()
        self.said = QtWidgets.QLabel()
        for label in (self.kind_said, self.said):
            label.setWordWrap(True)
            label.setFixedWidth(int(t.size("space_5")) * 34)
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        C.dim(self.kind_said)
        lay.addLayout(form)
        lay.addWidget(self.kind_said)
        lay.addWidget(self.said)
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(C.Button(ctx, TX.tr("Cancel"), on_click=self.reject, key=False))
        self.copy_button = C.Button(ctx, TX.tr("Copy"), kind="primary", on_click=self.accept, key=False)
        foot.addWidget(self.copy_button)
        lay.addLayout(foot)
        self.rate_timer = QtCore.QTimer(self)
        self.rate_timer.setInterval(300)
        self.rate_timer.timeout.connect(self.show_plan)
        self.look()

    def choose(self):
        from . import choosers
        got = choosers.folder(self.ctx, TX.tr("The folder the project is copied into"), self.to.text() or "/media", over=self)
        if got:
            self.to.setText(got)

    def settings(self):
        return {"to": self.to.text().strip(), "kind": self.kind.value(), "used": self.media and self.takes.value() == "used", "handles": int(self.handles.value() or 0),
                "renders": self.media and self.kind.value() == "travel" and self.renders.isChecked()}

    def look(self):
        """The engine asked what the copy takes (a dry run: the catalogs alone are read)."""
        s = self.settings()
        self.kind_said.setText(TX.tr(SAID[s["kind"]]))
        for w in (self.handles, self.handles_label):
            w.setEnabled(s["used"])
        self.renders.setEnabled(s["kind"] == "travel")  # a replacement takes everything
        self.plan = None
        if s["to"] and os.path.isdir(s["to"]):
            try:
                self.plan = self.ctx.engine.copy_project_out(s["to"], media=self.media, travel=s["kind"] == "travel", dry_run=True, used=s["used"], handles=s["handles"], renders=s["renders"])
            except Exception as ex:  # noqa: BLE001
                self.plan = {"refused": [str(ex)], "files": 0, "bytes": 0, "free": 0, "missing": 0, "parts": [], "sample": None}
        self.show_plan()

    def show_plan(self):
        s, p = self.settings(), self.plan
        if p is None:
            self.said.setText(TX.tr("Choose the folder it goes to.") if not s["to"] else TX.tr("{to} is not a folder here.", to=s['to']))
            C.tone(self.said, self.ctx.theme, "text")
            self.copy_button.setEnabled(False)
            return
        up = p.get("update")
        self.copy_button.setText(TX.tr("Update the copy") if up else TX.tr("Copy"))
        if p.get("reading"):
            # Asked again until the bins are read (the engine reads them meanwhile).
            self.said.setText(TX.tr("Reading the travel copy that is there, to see that nothing made in it would be lost…") if up
                              else TX.tr("Reading the project's bins to see what its sequences use…"))
            C.tone(self.said, self.ctx.theme, "text")
            self.copy_button.setEnabled(False)
            QtCore.QTimer.singleShot(1000, lambda: self.isVisible() and self.plan is p and self.look())
            return
        if p["refused"]:
            self.said.setText(TX.tr("This folder holds a travel copy of this project{made}. It can't be brought up to date: {why}.", made=made_text(up), why="; ".join(p["refused"])) if up
                              else TX.tr("It can't be copied there: {why}.", why="; ".join(p["refused"])))
            C.tone(self.said, self.ctx.theme, "error")
            self.copy_button.setEnabled(False)
            self.rate_timer.stop()
            return
        new_files, new_bytes = p["files"] - p.get("there_files", 0), max(0, p["bytes"] - p.get("there_bytes", 0))
        if up and not self.media:
            text = TX.tr("This folder holds a travel copy of this project{made}. Updating it replaces its project and bins with this project as it is now; "
                         "the ones there go to the trash on that drive. No media is copied.", made=made_text(up))
        elif not self.media:
            text = TX.tr("The project and its bins alone, into {to}: no media. Opened where its media already is, every clip finds it.", to=s['to'])
        else:
            how = ""
            if p.get("sample") and p["bytes"]:
                key = (p["sample"], s["to"])
                if key not in self.rates:
                    self.rates[key] = None
                    from .avid_convert import file_copy_rate
                    threading.Thread(target=lambda: self.rates.__setitem__(key, file_copy_rate(*key) or 0), daemon=True).start()
                    self.rate_timer.start()
                rate = self.rates[key]
                if rate is None:
                    how = TX.tr("; timing a copy between the two…")
                else:
                    self.rate_timer.stop()
                    how = TX.tr(", {time} at the {rate} MB/s a copy between the two ran at", time=time_text(new_bytes / 1e6 / rate), rate=f"{rate:,.0f}") if rate and new_bytes else ""
            if up:
                text = " ".join((
                    TX.tr("This folder holds a travel copy of this project{made}. Updating it replaces its project and bins with this project as it is now; the ones there go to the trash on that drive.", made=made_text(up)),
                    TX.trn("{n:,} file new or changed since, {size}, is copied;", "{n:,} files new or changed since, {size}, are copied;", new_files, size=size_text(new_bytes)) if new_files
                    else TX.tr("No media is new or changed since;"),
                    TX.trn("{n:,} file already there is kept as it is.", "{n:,} files already there are kept as they are.", p.get('there_files', 0)),
                    TX.tr("{free} free there{how}. Each copy is checked against its source; nothing on the drive is removed.", free=size_text(p['free']), how=how)))
            else:
                text = (TX.tr("It takes {files} files, {size}; {free} free there{how}. Each copy is checked against its source; nothing at the source is changed.",
                              files=f"{p['files']:,}", size=size_text(p['bytes']), free=size_text(p['free']), how=how)
                        if p["files"] else TX.tr("This project has no media yet: the project and its bins alone go ({free} free there).", free=size_text(p['free'])))
            if s["used"] and (p["files"] or p.get("left_out")):
                text += " " + used_text(p, s["handles"])
            if p.get("renders") and s["kind"] == "travel":
                text += " " + (TX.tr("Its timeline renders ({size}) go too.", size=size_text(p['renders'])) if s["renders"]
                               else TX.tr("Its timeline renders ({size}) stay behind: what they cover is rendered again there if wanted.", size=size_text(p['renders'])))
            if p["missing"]:
                text += " " + TX.trn("{n:,} file it uses is not connected now: left out, their clips offline in the copy.",
                                     "{n:,} files it uses are not connected now: left out, their clips offline in the copy.", p['missing'])
        self.said.setText(text)
        C.tone(self.said, self.ctx.theme, "warn" if self.media and p["missing"] else "text")
        self.copy_button.setEnabled(True)
        self.adjustSize()

    def reject(self):
        self.rate_timer.stop()
        super().reject()


def made_text(up):
    """When the travel copy there was made, and by whom, in words."""
    if up.get("at") and up.get("by"):
        return TX.tr(", made {when} by {who}", when=up['at'], who=up['by'])
    if up.get("at"):
        return TX.tr(", made {when}", when=up['at'])
    return TX.tr(" by {who}", who=up['by']) if up.get("by") else ""


def used_text(p, handles):
    """What a copy of only what is used leaves behind, in words (the engine's dry run)."""
    pieces, left = p.get("pieces", 0), p.get("left_out", 0)
    parts = []
    if pieces:
        parts.append(TX.tr("Of {clips} only the part used goes, with {frames} more each side: a trim past that finds nothing there.",
                           clips=TX.trn("{n:,} clip", "{n:,} clips", pieces), frames=TX.trn("{n:,} frame", "{n:,} frames", handles)))
    if left:
        parts.append(TX.trn("{n:,} clip no sequence uses is left out, and offline in the copy.", "{n:,} clips no sequence uses are left out, and offline in the copy.", left))
    if not parts:
        parts.append(TX.tr("Every clip is used nearly whole, so all of it goes."))
    parts.append(TX.tr("Proxies are left out."))
    return " ".join(parts)


def copy_out(ctx, media, to=None, kind=None, used=False, handles=HANDLES, renders=False):
    """The open project copied to folder `to` as `kind` ("travel" or "replacement"); asked
    for in a window when either is not given. With media, `used` takes only what its
    sequences use, `handles` frames more each side, and `renders` a travel copy's timeline
    renders too. Returns the engine's answer, or None."""
    shell = ctx.shell
    p = ctx.engine.project(header=True)
    if not p.get("open"):
        raise RuntimeError(TX.tr("no project is open: open the project to copy"))
    if to is None or kind is None:
        box = CopyBox(ctx, media, to or "", kind or "travel", used, handles, renders)
        if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        s = box.settings()
        to, kind, used, handles, renders = s["to"], s["kind"], s["used"], s["handles"], s["renders"]
    if kind not in ("travel", "replacement"):
        raise RuntimeError(TX.tr("a copy is \"travel\" or \"replacement\""))
    used = bool(used and media)
    got = ctx.engine.copy_project_out(to, media=media, travel=kind == "travel", used=used, handles=int(handles) if used else 0, renders=bool(renders and media))
    name = os.path.splitext(os.path.basename(got["project"]))[0]
    up = TX.tr("The travel copy there is brought up to date: its project replaced with this one, the one there in the trash. ") if got.get("update") else ""
    if got["job"]:
        shell.project_copy = {"job": got["job"], "name": name, "to": to, "said": False}
        shell.say(up + (TX.tr("Copying what is new of {name}'s media to {to} in the background (the activity indicator shows how far)", name=name, to=to) if up
                        else TX.tr("Copying {name} and its media to {to} in the background (the activity indicator shows how far)", name=name, to=to)))
    else:
        shell.say(up.strip() if up else TX.tr("{name} copied to {to}", name=name, to=to) if media else TX.tr("{name} copied to {to}, without media", name=name, to=to))
    return got


@action("project.copy_with_media", "Copy project and media…")
def copy_with_media(ctx, to=None, kind=None, used=False, handles=HANDLES, renders=False):
    """The open project copied to another drive with its media: its project file and bins,
    its libraries, and every file they use where it is, copied in. Asked first: the folder
    it goes to, and whether the copy is a travel project (it goes out and comes back,
    versioning up each sequence when it is first changed) or a replacement (the project
    from then on). What it takes is said before anything is copied; the copy runs in the
    background, each file checked against its source. `used`: only what its sequences use
    goes, each clip's used part with `handles` frames more each side, a clip no sequence
    uses left out. `renders`: a travel copy's timeline renders go too (a replacement
    always takes them)."""
    return copy_out(ctx, True, to, kind, used, handles, renders)


@action("project.copy_without_media", "Copy project without media…")
def copy_without_media(ctx, to=None, kind=None):
    """The open project and its bins copied to another folder with no media: small enough
    to send. Opened where its media already is, every clip finds it. A travel project or a
    replacement, as Copy project and media… asks."""
    return copy_out(ctx, False, to, kind)


def names(items, most=5):
    """A few names said, and how many more."""
    said = ", ".join(f"“{n}”" for n in items[:most])
    return TX.tr("{names} and {more} more", names=said, more=f"{len(items) - most:,}") if len(items) > most else said


def count(n, one, many=None):
    """A count of things, in words: `one` names them as COUNTED does."""
    return COUNTED[one](n)


COUNTED = {
    "file": lambda n: TX.trn("{n:,} file", "{n:,} files", n),
    "sequence": lambda n: TX.trn("{n:,} sequence", "{n:,} sequences", n),
    "bin": lambda n: TX.trn("{n:,} bin", "{n:,} bins", n),
    "clip": lambda n: TX.trn("{n:,} clip", "{n:,} clips", n),
    "new bin": lambda n: TX.trn("{n:,} new bin", "{n:,} new bins", n),
    "new clip": lambda n: TX.trn("{n:,} new clip", "{n:,} new clips", n),
    "clip or bin": lambda n: TX.trn("{n:,} clip or bin", "{n:,} clips and bins", n),
    "of those was": lambda n: TX.trn("{n:,} of those was", "{n:,} of those were", n),
}


def made_away(media, where):
    """Where what the parts made away hold is, in words: media ingested away, timeline
    renders made away (with how much), or both, in the folders `where` or not connected.
    A part that says nothing of itself holds media."""
    has_media = any(m.get("files", 1) for m in media)
    renders = sum(m.get("renders", 0) for m in media)
    size, folders = size_text(renders), ", ".join(where)
    if has_media and renders:
        return TX.tr("Media ingested away and timeline renders made away ({size}) are in {where}, and play from there until that part of the library is moved home: "
                     "now, below, or later with the Media tool (File ▸ Media tool…).", size=size, where=folders) if where else \
            TX.tr("Media ingested away and timeline renders made away ({size}) is not connected now: what plays from it is offline until its drive is.", size=size)
    if renders:
        return TX.tr("Timeline renders made away ({size}) are in {where}, and play from there until that part of the library is moved home: "
                     "now, below, or later with the Media tool (File ▸ Media tool…).", size=size, where=folders) if where else \
            TX.tr("Timeline renders made away ({size}) is not connected now: what plays from it is offline until its drive is.", size=size)
    return TX.tr("Media ingested away is in {where}, and plays from there until that part of the library is moved home: "
                 "now, below, or later with the Media tool (File ▸ Media tool…).", where=folders) if where else \
        TX.tr("Media ingested away is not connected now: what plays from it is offline until its drive is.")


def move_label(media):
    has_media = any(m.get("files", 1) for m in media)
    renders = any(m.get("renders", 0) for m in media)
    what = TX.tr("the media and renders made away") if has_media and renders else TX.tr("the renders made away") if renders and not has_media else TX.tr("the media ingested away")
    return TX.tr("Move {what} home too", what=what)


def back_text(r):
    """What a read of a travel copy (the engine's GetProjectBack) would bring, in words."""
    rep = r.get("report") or {}
    beside = r.get("renders_beside") or {}
    if rep.get("nothing") and not beside:
        return TX.tr("Nothing was made or changed in it since it left that is not here already.")
    lines = [TX.tr("Nothing else was made or changed in it since it left that is not here already.")] if rep.get("nothing") else []
    v = rep.get("versions") or []
    if v:
        how = TX.tr("it comes as a new version beside the one here, which is not changed") if len(v) == 1 else TX.tr("each comes as a new version beside the one here, which is not changed")
        lines.append(TX.tr("{sequences} changed away: {how} ({names}).", sequences=count(len(v), 'sequence'), how=how, names=names([x['name'] for x in v])))
    made = [t for t in (count(len(rep.get("sequences") or []), "sequence") if rep.get("sequences") else "",
                        count(len(rep.get("bins") or []), "bin") if rep.get("bins") else "",
                        count(rep.get("clips", 0), "clip") if rep.get("clips") else "") if t]
    if made:
        lines.append(TX.tr("Made away, and coming as they are: {things}.", things=", ".join(made)))
    if rep.get("changed"):
        lines.append(TX.tr("{things} renamed, marked or set away: changed here the same way.", things=count(rep['changed'], 'clip or bin', 'clips and bins')))
    if rep.get("both"):
        lines.append(TX.tr("{some} changed here too; the travel copy's is taken ({names}).", some=count(len(rep['both']), 'of those was', 'of those were'), names=names([x['name'] for x in rep['both']])))
    rest = [t for t in (TX.trn("{n:,} thing moved between bins", "{n:,} things moved between bins", rep.get("moved", 0)) if rep.get("moved") else "",
                        TX.trn("{n:,} marker on clips", "{n:,} markers on clips", rep.get("marks", 0)) if rep.get("marks") else "") if t]
    if rest:
        lines.append(TX.tr("Also: {things}.", things=", ".join(rest)))
    media = [m for m in (r.get("media") or [])]
    if media:
        where = sorted({m["folder"] for m in media if m.get("folder")})
        lines.append(made_away(media, where))
    if beside:
        lines.insert(0 if rep.get("nothing") else len(lines), TX.tr("Timeline renders made away ({size}) are beside the travel project, in {folder}: "
                                                                              "what was rendered there is rendered again here unless they are copied home, below.", size=size_text(beside['bytes']), folder=beside['folder']))
    if not rep.get("nothing"):
        lines.append(TX.tr("Nothing here is removed or replaced. Each bin something comes into is marked in the bin list. One undo takes it all back."))
    return "\n\n".join(lines)


def home_choices(e):
    """This machine's media locations a part can be moved home to: where ingest would put
    media now first (the storage table's order, those with room), then the others."""
    try:
        first = [x["location"] for x in e.storage() if x.get("room")]
    except Exception:  # noqa: BLE001
        first = []
    try:
        rest = sorted(n for n in e.status().media_locations if n not in first)
    except Exception:  # noqa: BLE001
        rest = []
    return first + rest


def move_plan(e, parts, to):
    """What moving `parts` (library parts ingested away) to media location `to` would
    take, as the engine's dry run of them together says: {"bytes", "files", "free",
    "seconds", "refused"}."""
    try:
        return e.move_library_part(list(parts), to, dry_run=True)
    except Exception as ex:  # noqa: BLE001
        return {"bytes": 0, "files": 0, "free": 0, "seconds": 0, "refused": [str(ex)]}


class BackBox(QtWidgets.QDialog):
    """Which travel copy is brought back, and what it would bring, said before it is."""

    def __init__(self, ctx, path=""):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx = ctx
        self.read = None  # the engine's answer for the file shown
        t = ctx.theme
        self.setWindowTitle(TX.tr("Bring project back"))
        lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_5"))
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(t.size("space_4")))
        form = QtWidgets.QFormLayout()
        form.setSpacing(int(t.size("space_3")))
        row = QtWidgets.QHBoxLayout()
        self.path = QtWidgets.QLineEdit(path)
        self.path.setPlaceholderText(TX.tr("The travel copy's project file"))
        self.path.setMinimumWidth(int(t.size("space_5")) * 20)
        self.path.editingFinished.connect(self.look)
        row.addWidget(self.path, 1)
        row.addWidget(C.Button(ctx, TX.tr("Choose…"), on_click=self.choose, key=False))
        form.addRow(TX.tr("From"), row)
        lay.addLayout(form)
        self.said = QtWidgets.QLabel()
        self.said.setWordWrap(True)
        self.said.setFixedWidth(int(t.size("space_5")) * 34)
        self.said.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.said)
        # Media ingested away, its drive connected: moved home with what is brought.
        self.media = QtWidgets.QWidget()
        mv = QtWidgets.QVBoxLayout(self.media)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(int(t.size("space_2")))
        self.move = C.Toggle(ctx, TX.tr("Move the media ingested away home too"), True, lambda _on: self.plan())
        mv.addWidget(self.move)
        to = QtWidgets.QHBoxLayout()
        to.setSpacing(int(t.size("space_3")))
        self.where_label = C.dim(QtWidgets.QLabel("To"))
        to.addWidget(self.where_label)
        self.where = QtWidgets.QComboBox()
        self.where.currentIndexChanged.connect(lambda _i: self.plan(chosen=True))
        to.addWidget(self.where)
        to.addStretch(1)
        mv.addLayout(to)
        self.move_said = QtWidgets.QLabel()
        self.move_said.setWordWrap(True)
        self.move_said.setFixedWidth(int(t.size("space_5")) * 34)
        mv.addWidget(self.move_said)
        self.media.hide()
        lay.addWidget(self.media)
        self.parts = []  # the parts ingested away whose drive is connected
        # Renders made away beside the travel project (a project with no library of its
        # own): copied beside this one.
        self.beside = QtWidgets.QWidget()
        bv = QtWidgets.QVBoxLayout(self.beside)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(int(t.size("space_2")))
        self.renders = C.Toggle(ctx, TX.tr("Copy the renders made away home too"), True, lambda _on: self.say_renders())
        bv.addWidget(self.renders)
        self.renders_said = C.dim(QtWidgets.QLabel())
        self.renders_said.setWordWrap(True)
        self.renders_said.setFixedWidth(int(t.size("space_5")) * 34)
        bv.addWidget(self.renders_said)
        self.beside.hide()
        lay.addWidget(self.beside)
        self.renders_there = None  # the read's "renders_beside"
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(C.Button(ctx, TX.tr("Cancel"), on_click=self.reject, key=False))
        self.bring = C.Button(ctx, TX.tr("Bring back"), kind="primary", on_click=self.accept, key=False)
        foot.addWidget(self.bring)
        lay.addLayout(foot)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.show_read)
        self.look()

    def choose(self):
        from . import choosers
        from .projects import EXT
        got = choosers.file(self.ctx, TX.tr("The travel copy to bring back"), self.path.text() or "/media", f"Projects (*{EXT})", over=self)
        if got:
            self.path.setText(got)
            self.look()

    def look(self):
        """The engine asked to read the copy (on a thread of its own)."""
        path = self.path.text().strip()
        self.read = None
        self.timer.stop()
        if path:
            try:
                self.ctx.engine.read_project_back(path)
                self.read = {"state": "reading"}
                self.timer.start()
            except Exception as ex:  # noqa: BLE001
                self.read = {"state": "failed", "note": str(ex)}
        self.show_read()

    def show_read(self):
        r, t = self.read, self.ctx.theme
        if r is not None and r.get("state") == "reading":
            try:
                r = self.read = self.ctx.engine.project_back()
            except Exception as ex:  # noqa: BLE001
                r = self.read = {"state": "failed", "note": str(ex)}
        state = (r or {}).get("state")
        if state != "reading":
            self.timer.stop()
        ok = state == "read" and (not (r.get("report") or {}).get("nothing") or bool(r.get("renders_beside")))
        self.only_renders = ok and bool((r.get("report") or {}).get("nothing"))
        self.said.setText(TX.tr("Choose the travel copy: the project file on the drive that went away.") if r is None
                          else TX.tr("Reading it…") if state == "reading"
                          else back_text(r) if state == "read"
                          else TX.tr("It can't be brought back: {why}.", why=r.get('note', '')))
        C.tone(self.said, t, "error" if state == "failed" else "text")
        self.offer(r if ok else None)
        self.offer_renders(r if ok else None)
        self.adjustSize()

    def offer(self, r):
        """The move home offered for what `r` (a read with something to bring) says was
        ingested away and is connected; nothing offered otherwise."""
        there = [m for m in ((r or {}).get("media") or []) if m.get("folder")]
        parts = [m["part"] for m in there]
        if parts != self.parts:
            self.parts = parts
            if parts:
                self.move.setText(move_label(there))
                self.where.blockSignals(True)
                self.where.clear()
                for name in home_choices(self.ctx.engine):
                    self.where.addItem(name)
                self.where.blockSignals(False)
                self.move.blockSignals(True)
                self.move.setChecked(self.where.count() > 0)
                self.move.blockSignals(False)
                self.plan()
        self.media.setVisible(bool(parts))

    def plan(self, chosen=False):
        """What the move would take and the room there, from the engine's dry run; one
        that can't go there is said why, and not made. `chosen`: another place was picked,
        which asks for the move again."""
        t = self.ctx.theme
        if chosen and not self.move.isChecked():
            self.move.blockSignals(True)
            self.move.setChecked(True)
            self.move.blockSignals(False)
        on = self.move.isChecked()
        self.where.setEnabled(on)
        self.where_label.setEnabled(on)
        if not on:
            self.move_said.setText(TX.tr("It stays on the travel drive and plays from there while that is connected."))
            C.tone(self.move_said, t, "text_dim")
            self.adjustSize()
            return
        to = self.where.currentText()
        plan = move_plan(self.ctx.engine, self.parts, to) if to else {"refused": [TX.tr("this machine has no media location to move it to")]}
        if plan["refused"]:
            self.move.blockSignals(True)
            self.move.setChecked(False)
            self.move.blockSignals(False)
            self.where_label.setEnabled(True)
            self.where.setEnabled(True)
            self.move_said.setText(TX.tr("It can't be moved there: {why}. It stays on the travel drive unless another place is chosen.", why='; '.join(plan['refused'])))
            C.tone(self.move_said, t, "error")
        else:
            self.move_said.setText(TX.tr("{size}, {files} · {free} free there · {time}. Each file is checked as it is copied; what is on the travel drive is left there.",
                                         size=size_text(plan['bytes']), files=count(plan['files'], 'file'), free=size_text(plan['free']), time=time_text(plan['seconds'])))
            C.tone(self.move_said, t, "text_dim")
        self.adjustSize()

    def offer_renders(self, r):
        """The copy home offered for renders `r` says are beside the travel project."""
        there = (r or {}).get("renders_beside") or None
        if there != self.renders_there:
            self.renders_there = there
            self.say_renders()
        self.beside.setVisible(bool(there))
        # With nothing else to bring, the renders are what Bring back brings.
        self.bring.setEnabled(r is not None and (not self.only_renders or self.renders.isChecked()))

    def say_renders(self):
        b = self.renders_there or {}
        self.renders_said.setText(TX.tr("{size}, {files}, to {to}. Each file is checked as it is copied; what is on the travel drive is left there.", size=size_text(b.get('bytes', 0)), files=count(b.get('files', 0), 'file'), to=b.get('to', ''))
                                  if self.renders.isChecked() else TX.tr("They stay beside the travel project; what was rendered away is rendered again here."))
        self.bring.setEnabled(self.read is not None and self.read.get("state") == "read" and (not getattr(self, "only_renders", False) or self.renders.isChecked()))
        self.adjustSize()

    def renders_home(self):
        """Whether the renders beside the travel project are to be copied home."""
        return bool(self.renders_there) and self.renders.isChecked()

    def move_to(self):
        """The media location the media ingested away is to be moved to, or None."""
        return self.where.currentText() if self.parts and self.move.isChecked() and self.where.currentText() else None

    def reject(self):
        self.timer.stop()
        super().reject()


@action("project.bring_back", "Bring project back…")
def bring_back(ctx, path=None, move_to=None, renders=False):
    """A travel copy's work brought into the open project, the one it was copied from:
    each sequence changed away as a new version beside the one here (which is not
    changed), the sequences, bins and clips made away, and clips renamed or marked away.
    Nothing here is removed or replaced, each bin something comes into is marked, and it
    is one undo step. The window says what would come before anything changes; the travel
    copy itself is only read. Media ingested away is moved home with it when asked for
    (the window offers it; `move_to`, a media location, from a script): a background job,
    each file checked, what is on the travel drive left there. Timeline renders made away
    by a project with no library of its own are beside the travel project, and are copied
    beside this one the same way when asked for (the window offers it; `renders`, from a
    script). With `path` (the copy's project file) it is brought without asking."""
    import time
    e = ctx.engine
    if not e.project(header=True).get("open"):
        raise RuntimeError(TX.tr("no project is open: open the project the copy was made from"))
    if path is None:
        box = BackBox(ctx)
        if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        path = box.path.text().strip()
        move_to = box.move_to()
        renders = box.renders_home()
    else:
        e.read_project_back(path)
        t0 = time.monotonic()
        while e.project_back().get("state") == "reading" and time.monotonic() - t0 < 600:
            time.sleep(0.05)
    r = e.project_back()
    if r.get("state") != "read":
        raise RuntimeError(TX.tr("it can't be brought back: {why}", why=r.get('note') or TX.tr("it is not read")))
    beside = r.get("renders_beside") if renders else None
    nothing = (r.get("report") or {}).get("nothing")
    if nothing and not beside:
        ctx.shell.say(TX.tr("Nothing to bring back: it is all here already"))
        return r["report"]
    got = e.bring_project_back(path, renders=bool(beside), move_to=move_to or "")
    if got.get("renders_job"):
        ctx.shell.renders_home = {"job": got["renders_job"], "to": beside["to"], "said": False}
    if nothing:
        ctx.shell.say(TX.tr("The renders made away are being copied to {to}.", to=beside['to']))
        return got
    came = len(got.get("versions") or []) + len(got.get("sequences") or [])
    if got.get("moves"):
        ctx.shell.media_home = {"to": move_to, "said": False}
    elif got.get("moves_error"):
        ctx.shell.say(TX.tr("Brought back, but what was made away was not moved home: {moves_error}. Move it with the Media tool (File ▸ Media tool…).", moves_error=got['moves_error']))
        return got
    ctx.shell.say(TX.tr("Brought back: {sequences}, {bins}, {clips}; {marked} marked in the bin list. Undo takes it back.", sequences=count(came, 'sequence'),
                        bins=count(len(got.get('bins') or []), 'new bin'), clips=count(got.get('clips', 0), 'new clip'), marked=count(got.get('marked', 0), 'bin')))
    return got


def moving_home(shell):
    """What the activity indicator says of media ingested away being moved home after a
    project was brought back (the engine's moves, GetMoves' "home"): (short, tip, failed
    key) or None. A move whose travel drive went away waits for it and carries on when it
    is back. When all are home it is said once in the status bar."""
    mh = getattr(shell, "media_home", None)
    if not mh:
        return None
    try:
        home = shell.engine.moves().get("home")
    except Exception:  # noqa: BLE001
        return None
    if not home:
        shell.media_home = None
        return None
    to = home["to"]
    if home["state"] == "failed":
        failed = home["notes"]
        if not mh["said"]:
            mh["said"] = True
            shell.say(TX.tr("What was made away was not all moved to {to}: {why}. It plays from the travel drive; move it with the Media tool (File ▸ Media tool…).", to=to, why='; '.join(failed)))
        return (None, TX.tr("Media moved home to {to} stopped: {why}", to=to, why='; '.join(failed)), f"home:{home['moves'][0]['job']}")
    if home["state"] == "done":
        shell.say(TX.tr("What was made away is home on {to}, every file checked. What is on the travel drive is left there.", to=to))
        shell.media_home = None
        return None
    if home["state"] == "waiting":
        return (TX.tr("Media home: waiting for the drive"), TX.tr("Moving what was made away to {to}: waiting for the travel drive; it carries on when the drive is connected.", to=to), None)
    bytes_done, total = home["bytes_done"], home["bytes"]
    share = bytes_done / total if total else 0
    return (TX.tr("Media home: {share}", share=f"{share:.0%}"), TX.tr("Moving what was made away to {to}: {done} of {size}", to=to, done=size_text(bytes_done), size=size_text(total)), None)


def renders_coming(shell):
    """What the activity indicator says of renders made away being copied beside the
    project after it was brought back: (short, tip, failed key) or None. When they are
    home it is said once in the status bar."""
    rh = getattr(shell, "renders_home", None)
    if not rh:
        return None
    try:
        job = next((x for x in shell.engine.project_copies() if x["job"] == rh["job"]), None)
    except Exception:  # noqa: BLE001
        return None
    if job is None:
        shell.renders_home = None
        return None
    if job["state"] == "copying":
        share = job["bytes_done"] / job["bytes"] if job["bytes"] else 0
        return (TX.tr("Renders home: {share}", share=f"{share:.0%}"), TX.tr("Copying the renders made away to {to}: {done} of {size}", to=rh['to'], done=size_text(job['bytes_done']), size=size_text(job['bytes'])), None)
    if job["state"] == "done":
        shell.say(TX.tr("The renders made away are home in {to}, every file checked. Those on the travel drive are left there.", to=rh['to']))
        shell.renders_home = None
        return None
    if not rh["said"]:
        rh["said"] = True
        shell.say(TX.tr("The renders made away were not all copied to {to}: {note}. Bring the project back again to carry on.", to=rh['to'], note=job['note']))
    return (None, TX.tr("Renders copied home to {to} {state}: {note}", to=rh['to'], state=job['state'], note=job['note']), f"renders:{rh['job']}")


def activity(shell):
    """What the activity indicator says of a project copy running: (short, tip, failed
    key) or None. When it ends it is said once in the status bar."""
    pc = getattr(shell, "project_copy", None)
    if not pc:
        return None
    try:
        job = next((x for x in shell.engine.project_copies() if x["job"] == pc["job"]), None)
    except Exception:  # noqa: BLE001
        return None
    if job is None:
        shell.project_copy = None
        return None
    if job["state"] == "copying":
        share = job["bytes_done"] / job["bytes"] if job["bytes"] else 0
        return (TX.tr("Copying {name}: {share}", name=pc['name'], share=f"{share:.0%}"),
                TX.tr("Copy of {name} to {to}: {files_done} of {files} files, {done} of {size}", name=pc['name'], to=pc['to'], files_done=f"{job['files_done']:,}", files=f"{job['files']:,}",
                      done=size_text(job['bytes_done']), size=size_text(job['bytes'])), None)
    if not pc["said"]:
        pc["said"] = True
        if job["state"] == "done":
            shell.say(TX.tr("{name} and its media are copied to {to}, every file checked. On the machine it is opened on, add that drive as a media location (the Project media tab ▸ Media locations…).", name=pc['name'], to=pc['to']))
        else:
            shell.say(TX.tr("The copy of {name} {state}: {note}", name=pc['name'], state=job['state'], note=job['note']))
    if job["state"] == "done":
        shell.project_copy = None
        return None
    return (None, TX.tr("Copy of {name} {state}: {note}", name=pc['name'], state=job['state'], note=job['note']), f"copy:{pc['job']}")
