"""File ▸ Import ▸ Avid project…: one window asks
where the Avid project and its media are, what to bring in, where the editbrain project
and its library go, and whether to transcribe and find faces; Look reads what it would
take (the converter's plan: files, size, what is missing) and Convert does it, in the
background, the activity indicator saying how far.

The converter is a program of its own (python/editbrain_avid, in its own venv:
scripts/avid_setup.sh), run here with --json so each line it says comes as JSON
(docs/avid-conversion.md). It only reads the Avid project and media; the window refuses
an editbrain project or library inside either. The project is opened here first, so the
editor sees it fill as the conversion goes. Each file it ingests is transcribed and read
for faces by the engine once it is in (ingest's transcribe and faces, whatever Transcribe
and Find faces when ingesting say).

Kept as last used, in the "avid.convert" preference: {"project", "roots", "folder",
"location", "transcribe", "faces", "copy"}."""

import json
import os
import shutil
import threading
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import runtime
from editbrain import text as TX

from . import controls as C
from .actions import action

LAST = "avid.convert"
WORK = os.path.join(runtime.data_home(), "editbrain", "avid")
PYTHON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # where editbrain_avid is
MEDIA_FOLDER = "Avid MediaFiles"  # not text
LOOK_UP = 3  # how far above the Avid project its media's shares are looked for


def converter_python():
    """The converter's Python (its venv), or None if it isn't set up."""
    p = os.environ.get("EDITBRAIN_AVID_PYTHON") or runtime.venv_python(os.path.join(WORK, "venv"))
    return p if os.path.exists(p) else None


def media_roots(project):
    """The folders its media may be in: each folder holding an "Avid MediaFiles" folder,
    among the Avid project's own folders above it and their neighbors (on a NAS, each
    share), nearest first. Only names are read: one listing a folder."""
    out, seen = [], set()
    here = os.path.abspath(project)
    for _ in range(LOOK_UP):
        up = os.path.dirname(here)
        if up == here:
            break
        here = up
        try:
            names = sorted(os.listdir(here))
        except OSError:
            continue
        for d in [here] + [os.path.join(here, n) for n in names if not n.startswith(".")]:
            if d not in seen and os.path.isdir(os.path.join(d, MEDIA_FOLDER)):
                seen.add(d)
                out.append(d)
    return out


# Folders the converter passes over (editbrain_avid/project.py's SKIP_DIRS, kept the same).
SKIP_DIRS = {"Attic",  # not text "Unity Attic", "Avid Attic", "@Recently-Snapshot", "@Recycle",
             "$RECYCLE.BIN", "System Volume Information", "SearchData", "Statistics"}


def avid_bins(project):
    """The project's bins (.avb), each as its path in the project folder, as the converter
    finds them (editbrain_avid.project.find_bins)."""
    out = []
    for dp, ds, fs in os.walk(project):
        ds[:] = sorted(d for d in ds if d not in SKIP_DIRS and "Attic" not in d and not d.startswith("@"))
        out.extend(os.path.relpath(os.path.join(dp, f), project) for f in sorted(fs) if f.lower().endswith(".avb") and not f.startswith("._"))
    return out


def inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(os.path.join(folder, ""))


def problem(s, locations):
    """What stops this conversion, in words, or ""."""
    if not converter_python():
        return TX.tr("The converter isn't set up on this machine: run scripts/avid_setup.sh in a terminal.")
    if not s["project"] or not os.path.isdir(s["project"]):
        return TX.tr("Choose the Avid project's folder.")
    if not any(f.lower().endswith(".avp") for f in os.listdir(s["project"])) and not avid_bins(s["project"])[:1]:
        return TX.tr("{project} has no Avid project or bins in it.", project=s['project'])
    if not s["roots"]:
        return TX.tr("Add a folder its media is in.")
    if s["what"] == "bins" and not s["bins"]:
        return TX.tr("Choose the bins to bring in.")
    if not s["name"].strip():
        return TX.tr("Name the editbrain project.")
    if not s["folder"]:
        return TX.tr("Choose where the editbrain project goes.")
    if not s["location"] or s["location"] not in locations:
        return TX.tr("Choose where its library goes.")
    for mine, why in ((s["folder"], TX.tr_later("The editbrain project can't go in {theirs}: the Avid project and its media are only read.")),
                      (locations[s["location"]], TX.tr_later("The library can't go in {theirs}: the Avid project and its media are only read."))):
        for theirs in [s["project"], *s["roots"]]:
            if inside(mine, theirs) or inside(theirs, mine):
                return TX.tr(why, theirs=theirs)
    return ""


SAMPLE = 64 << 20  # how much is copied to time a copy from the Avid media to the library's place


def copy_rate(root, place):
    """MB/s a copy from the Avid media under `root` to folder `place` runs at: one media
    file's first 64 MB read and written there (a file of its own, removed after), the
    slower of the two; None if neither could be timed. The Avid media is only read."""
    src = None
    for d, _dirs, files in os.walk(os.path.join(root, MEDIA_FOLDER)):
        for f in files:
            p = os.path.join(d, f)
            try:
                if os.path.getsize(p) >= SAMPLE // 4:
                    src = p
                    break
            except OSError:
                continue
        if src:
            break
    return file_copy_rate(src, place) if src else None


def file_copy_rate(src, place):
    """MB/s a copy of file `src` to folder `place` runs at: its first 64 MB read and
    written there (a file of its own, removed after), the slower of the two; None if it
    could not be timed. `src` is only read."""
    out = os.path.join(place, f".editbrain-copy-timing-{os.getpid()}")
    try:
        t0 = time.perf_counter()
        with open(src, "rb") as f:
            data = f.read(SAMPLE)
        read = time.perf_counter() - t0
        t0 = time.perf_counter()
        with open(out, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        wrote = time.perf_counter() - t0
        return len(data) / 1e6 / max(read, wrote, 1e-6)
    except OSError:
        return None
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


RATE_OVER_S = 300


def time_left(seconds):
    """"about 35 min left", "about 2 h 10 min left", "under a minute left"."""
    if seconds < 60:
        return TX.tr("under a minute left")
    minutes = round(seconds / 60)
    if minutes < 60:
        return TX.tr("about {minutes} min left", minutes=minutes)
    return TX.tr("about {hours} h {minutes} min left", hours=minutes // 60, minutes=f"{minutes % 60:02d}")


class Conversion(QtCore.QObject):
    """The converter running: a look (its plan) or a conversion, the lines it says read as
    they come. `ended(event or None)` once it stops: its last {"done": …} event, else None."""
    said = QtCore.Signal(str)
    ended = QtCore.Signal(object)

    def __init__(self, shell, step, args):
        super().__init__()
        self.shell, self.step = shell, step
        self.last, self.media, self.done, self.error, self.failed = TX.tr("Starting"), None, None, "", False
        self.stage = None  # what comes after the media: [name, done, total]
        self.marks = []  # (when, how many done) of the step under way, for its rate
        self.proc = QtCore.QProcess(self)
        self.proc.setWorkingDirectory(PYTHON_DIR)
        self.proc.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.SeparateChannels)
        self.proc.readyReadStandardOutput.connect(self.read)
        self.proc.readyReadStandardError.connect(self.read_errors)
        self.proc.finished.connect(self.finished)
        self.buf = b""
        env = QtCore.QProcessEnvironment.systemEnvironment()
        env.insert("EDITBRAIN_LANGUAGE", TX.language())  # its own program: told the language (docs/text.md)
        self.proc.setProcessEnvironment(env)
        self.proc.start(converter_python(), ["-m", "editbrain_avid", "--json", "--work", WORK, *args])

    def running(self):
        return self.proc.state() != QtCore.QProcess.ProcessState.NotRunning

    def stop(self):
        if self.running():
            self.proc.terminate()

    def short(self):
        if self.step == "look":
            return TX.tr("Looking at the Avid project")
        if self.stage:
            name, done, total = self.stage
            if name == "sequences":
                return TX.tr("Converting: sequence {at} of {total}", at=f"{min(done + 1, total):,}", total=f"{total:,}") + self.left(total)
            return TX.tr("Converting: making {total} {things}", total=f"{total:,}", things=name)
        if self.media:
            done, total = self.media
            return TX.tr("Converting: media {done} of {total}", done=f"{done:,}", total=f"{total:,}") + self.left(total)
        return TX.tr("Converting")

    def mark(self, done, now=None):
        """How far the step under way is, noted with the time: its rate is taken over the
        last few minutes of these, so a slow or fast stretch shows in the time left."""
        now = time.monotonic() if now is None else now
        if self.marks and done < self.marks[-1][1]:
            self.marks = []
        self.marks.append((now, done))
        while len(self.marks) > 2 and now - self.marks[1][0] > RATE_OVER_S:
            del self.marks[0]

    def left(self, total):
        """" · 1.6 a second · about 35 min left", once the rate is known."""
        if len(self.marks) < 2:
            return ""
        (t0, d0), (t1, d1) = self.marks[0], self.marks[-1]
        if t1 - t0 < 5 or d1 <= d0:
            return ""
        rate = (d1 - d0) / (t1 - t0)
        seconds = (total - d1) / rate
        per = TX.tr("{rate} a second", rate=f"{rate:.1f}") if rate >= 1 else TX.tr("{rate} a minute", rate=f"{rate * 60:.0f}")
        return f" · {per} · {time_left(seconds)}"

    def read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        *lines, self.buf = self.buf.split(b"\n")
        for line in lines:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if "say" in ev:
                self.last = str(ev["say"])
                self.said.emit(self.last)
            if "media" in ev:
                self.media = ev["media"]
                self.mark(self.media[0])
            if "stage" in ev:
                if not self.stage or self.stage[0] != ev["stage"][0]:
                    self.marks = []
                self.stage = ev["stage"]
                self.mark(self.stage[1])
            if "done" in ev:
                self.done = ev

    def read_errors(self):
        text = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip()
        if text:
            self.error = text.splitlines()[-1]

    def finished(self, *_):
        self.read()
        self.ended.emit(self.done)


class BinsBox(QtWidgets.QDialog):
    """The bins to bring in (each brings the bins it needs whole, as the converter does)."""

    def __init__(self, ctx, bins, chosen, parent):
        super().__init__(parent)
        t = ctx.theme
        self.setWindowTitle(TX.tr("Bins to bring in"))
        self.setMinimumSize(t.size("space_5") * 28, t.size("space_5") * 30)
        lay = QtWidgets.QVBoxLayout(self)
        pad = t.size("space_5")
        lay.setContentsMargins(pad, pad, pad, pad)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText(TX.tr("Find a bin"))
        self.find.textChanged.connect(self.filter)
        lay.addWidget(self.find)
        self.list = QtWidgets.QListWidget()
        for b in bins:
            it = QtWidgets.QListWidgetItem(b)
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Checked if b in chosen else QtCore.Qt.CheckState.Unchecked)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        note = QtWidgets.QLabel(TX.tr("Each bin brings in the bins its clips and sequences need, whole."))
        note.setWordWrap(True)
        C.dim(note)
        lay.addWidget(note)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        cancel = C.Button(ctx, TX.tr("Cancel"), on_click=self.reject, key=False)
        ok = C.Button(ctx, TX.tr("Choose"), kind="primary", on_click=self.accept, key=False)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def filter(self, text):
        text = text.lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(text) and text not in it.text().lower())

    def chosen(self):
        return [self.list.item(i).text() for i in range(self.list.count()) if self.list.item(i).checkState() == QtCore.Qt.CheckState.Checked]


class ConvertBox(QtWidgets.QDialog):
    """The window: where things are and go, Look, then Convert. Closing it stops a look
    under way; a conversion started goes on without it."""

    def __init__(self, ctx, settings):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx, self.s = ctx, dict(settings)
        self.look, self.plan = None, None
        t = ctx.theme
        self.setWindowTitle(TX.tr("Convert an Avid project"))
        self.setMinimumWidth(t.size("space_5") * 50)
        pad = t.size("space_5")
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(pad, pad, pad, pad)
        form.setSpacing(t.size("space_3"))

        def chooser_row(field, on_choose, label=None):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(field, 1)
            row.addWidget(C.Button(ctx, label or TX.tr("Choose…"), on_click=on_choose, key=False))
            return row

        self.project = QtWidgets.QLineEdit(self.s.get("project", ""))
        self.project.setPlaceholderText(TX.tr("The folder with its .avp and bins"))
        self.project.editingFinished.connect(self.project_changed)
        form.addRow(TX.tr("Avid project"), chooser_row(self.project, self.choose_project))
        self.roots = QtWidgets.QListWidget()
        self.roots.setMaximumHeight(t.size("header_h") * 6)
        self.roots.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        roots_row = QtWidgets.QVBoxLayout()
        roots_row.addWidget(self.roots)
        rb = QtWidgets.QHBoxLayout()
        self.roots_said = QtWidgets.QLabel()
        C.dim(self.roots_said)
        rb.addWidget(self.roots_said, 1)
        rb.addWidget(C.Button(ctx, TX.tr("Add…"), on_click=self.add_roots, key=False))
        rb.addWidget(C.Button(ctx, TX.tr("Remove"), on_click=self.remove_roots, key=False))
        roots_row.addLayout(rb)
        form.addRow(TX.tr("Its media"), roots_row)
        what = QtWidgets.QHBoxLayout()
        self.what = C.Segmented(ctx, [("whole", TX.tr("Whole project")), ("bins", TX.tr("Chosen bins"))], self.s.get("what", "whole"), self.what_changed)
        what.addWidget(self.what)
        self.bins_button = C.Button(ctx, TX.tr("Choose bins…"), on_click=self.choose_bins, key=False)
        what.addWidget(self.bins_button)
        self.bins_said = QtWidgets.QLabel()
        C.dim(self.bins_said)
        what.addWidget(self.bins_said, 1)
        form.addRow(TX.tr("Bring in"), what)

        self.name = QtWidgets.QLineEdit(self.s.get("name", ""))
        self.name.setPlaceholderText(TX.tr("Its name"))
        # Room for a name whatever the folder beside it is called: a long folder's name
        # is cut short in its box, never the project's name or the row's label.
        self.name.setMinimumWidth(t.size("space_5") * 8)
        self.folder = QtWidgets.QComboBox()
        self.folder.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.folder.setMinimumContentsLength(12)
        proj = QtWidgets.QHBoxLayout()
        proj.addWidget(self.name, 1)
        proj.addWidget(QtWidgets.QLabel("in"))
        proj.addWidget(self.folder, 1)
        proj.addWidget(C.Button(ctx, TX.tr("Add a folder…"), on_click=self.add_folder, key=False))
        form.addRow(TX.tr("editbrain project"), proj)
        self.location = QtWidgets.QComboBox()
        self.location.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.location.setMinimumContentsLength(12)
        lib = QtWidgets.QHBoxLayout()
        lib.addWidget(self.location, 1)
        lib.addWidget(C.Button(ctx, TX.tr("Add a place…"), on_click=self.add_location, key=False))
        form.addRow(TX.tr("Library"), lib)

        # Asked plainly, what each costs under it: a project whose media is used where it
        # is plays only while that media is connected, which nobody should learn away from it.
        self.media = C.Segmented(ctx, [("link", TX.tr("Use where it is")), ("copy", TX.tr("Copy into the library"))],
                                 "copy" if self.s.get("copy") else "link", lambda _k: self.check())
        self.media_said = QtWidgets.QLabel()
        self.media_said.setWordWrap(True)
        self.media_said.setMinimumWidth(1)
        self.rates = {}  # (a media folder, the library's place) -> MB/s copied between them, or None while measured
        self.rate_timer = QtCore.QTimer(self)
        self.rate_timer.setInterval(300)
        self.rate_timer.timeout.connect(self.check)
        media = QtWidgets.QVBoxLayout()
        media.setSpacing(t.size("space_1"))
        media.addWidget(self.media, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        media.addWidget(self.media_said)
        form.addRow(TX.tr("Media files"), media)

        toggles = QtWidgets.QHBoxLayout()
        self.transcribe = C.Toggle(ctx, TX.tr("Transcribe"), self.s.get("transcribe", True), lambda _on: self.check())
        self.faces = C.Toggle(ctx, TX.tr("Find faces"), self.s.get("faces", True), lambda _on: self.check())
        toggles.addWidget(self.transcribe)
        toggles.addWidget(self.faces)
        as_in = QtWidgets.QLabel(TX.tr("as the files come in"))
        C.dim(as_in)
        toggles.addWidget(as_in)
        toggles.addStretch(1)
        form.addRow("", toggles)

        self.said = QtWidgets.QLabel()
        self.said.setWordWrap(True)
        form.addRow(self.said)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(C.Button(ctx, TX.tr("Cancel"), on_click=self.reject, key=False))
        self.look_button = C.Button(ctx, TX.tr("Look"), on_click=self.start_look, key=False)
        buttons.addWidget(self.look_button)
        self.convert_button = C.Button(ctx, TX.tr("Convert"), kind="primary", on_click=self.accept, key=False)
        buttons.addWidget(self.convert_button)
        form.addRow(buttons)

        for w in (self.name,):
            w.textChanged.connect(lambda _t: self.check())
        self.folder.currentIndexChanged.connect(lambda _i: self.check())
        self.location.currentIndexChanged.connect(lambda _i: self.check())
        self.fill_places()
        self.show_roots(self.s.get("roots") or (media_roots(self.s["project"]) if self.s.get("project") else []))
        self.check()

    # What is chosen.

    def settings(self):
        return {"project": self.project.text().strip(), "roots": [self.roots.item(i).text() for i in range(self.roots.count())],
                "what": self.what.value(), "bins": list(self.s.get("bins") or []),
                "name": self.name.text().strip(), "folder": self.folder.currentData() or "", "location": self.location.currentData() or "",
                "transcribe": self.transcribe.isChecked(), "faces": self.faces.isChecked(), "copy": self.media.value() == "copy"}

    def locations(self):
        return dict(self.ctx.engine.status().media_locations)

    def fill_places(self, folder=None, location=None):
        e = self.ctx.engine
        folders = e.projects().get("folders") or {}
        self.folder.blockSignals(True)
        self.folder.clear()
        for n, p in sorted(folders.items()):
            self.folder.addItem(f"{n} ({p})", p)
        want = folder or self.s.get("folder")
        self.folder.setCurrentIndex(max(0, self.folder.findData(want)) if want else 0)
        self.folder.blockSignals(False)
        self.location.blockSignals(True)
        self.location.clear()
        for n, p in sorted(self.locations().items()):
            self.location.addItem(f"{n} ({p})", n)
        want = location or self.s.get("location")
        self.location.setCurrentIndex(max(0, self.location.findData(want)) if want else 0)
        self.location.blockSignals(False)

    def show_roots(self, roots):
        self.roots.clear()
        self.roots.addItems(roots)
        self.roots_said.setText(f"{len(roots)} folder{'s' if len(roots) != 1 else ''} with {MEDIA_FOLDER}" if roots else TX.tr("None found yet: add the folders its media is in"))
        self.check()

    def media_cost(self, s, looked):
        """What the choice of Media files costs, in words, and what stops it (or ""): used
        where it is, the shares the project will need connected; copied, the gigabytes,
        the room in the library's place and how long, at the rate measured between the two."""
        gb = self.plan["bytes"] / 1e9 if looked else None
        if not s["copy"]:
            names = [os.path.basename(os.path.normpath(r)) or r for r in s["roots"]]
            shown = TX.tr("{names} and {more} more", names=", ".join(names[:3]), more=len(names) - 3) if len(names) > 3 else ", ".join(names[:3])
            size = f"{gb:,.0f}" if looked else ""
            if not names:
                stay = (TX.tr("The picture and sound files stay where they are ({gb} GB), so the project plays only while its media is connected: "
                              "taken elsewhere without them, its clips are offline.", gb=size) if looked
                        else TX.tr("The picture and sound files stay where they are, so the project plays only while its media is connected: "
                                   "taken elsewhere without them, its clips are offline."))
            elif len(names) == 1:
                stay = (TX.tr("The picture and sound files stay where they are ({gb} GB), so the project plays only while {shown} is connected: "
                              "taken elsewhere without it, its clips are offline.", gb=size, shown=shown) if looked
                        else TX.tr("The picture and sound files stay where they are, so the project plays only while {shown} is connected: "
                                   "taken elsewhere without it, its clips are offline.", shown=shown))
            else:
                stay = (TX.tr("The picture and sound files stay where they are ({gb} GB), so the project plays only while {shown} are connected: "
                              "taken elsewhere without them, its clips are offline.", gb=size, shown=shown) if looked
                        else TX.tr("The picture and sound files stay where they are, so the project plays only while {shown} are connected: "
                                   "taken elsewhere without them, its clips are offline.", shown=shown))
            return stay + " " + TX.tr("The conversion still reads every file, for waveforms and for the transcripts and faces ticked below: hours on a feature."), ""
        place = self.locations().get(s["location"])
        if not looked or not place:
            return TX.tr("Copied into the library unchanged: the project plays without the Avid media. Look says how much and how long the copy adds."), ""
        try:
            free = shutil.disk_usage(place).free / 1e9
        except OSError:
            free = None
        if free is not None and gb > free:
            return TX.tr("{gb} GB to copy, and {place} has {free} GB free.", gb=f"{gb:,.0f}", place=place, free=f"{free:,.0f}"), TX.tr("The library's place has no room for the media: {gb} GB to copy, {free} GB free.", gb=f"{gb:,.0f}", free=f"{free:,.0f}")
        key = (s["roots"][0], place)
        if key not in self.rates:
            self.rates[key] = None
            threading.Thread(target=lambda: self.rates.__setitem__(key, copy_rate(*key) or 0), daemon=True).start()
            self.rate_timer.start()
        rate = self.rates[key]
        if rate is None:
            how = TX.tr("; timing a copy between the two…")
        else:
            self.rate_timer.stop()
            hours = gb * 1000 / rate / 3600 if rate else 0
            mins = max(1, round(hours * 60))
            took = TX.tr("{hours} hours", hours=f"{hours:.0f}") if hours >= 1.5 else TX.trn("{n} minute", "{n} minutes", mins)
            how = TX.tr(", about {took} at the {rate} MB/s a copy between the two ran at", took=took, rate=f"{rate:,.0f}") if rate else ""
        head = TX.tr("{gb} GB copied into the library", gb=f"{gb:,.0f}") if free is None else TX.tr("{gb} GB copied into the library ({free} GB free there)", gb=f"{gb:,.0f}", free=f"{free:,.0f}")
        return head + how + ". " + TX.tr("That is on top of reading every file for waveforms, transcripts and faces. The project then plays without the Avid media."), ""

    def check(self):
        s = self.settings()
        self.bins_button.setVisible(s["what"] == "bins")
        self.bins_said.setText(TX.tr("{count} chosen", count=len(s["bins"])) if s["what"] == "bins" else "")
        bad = problem(s, self.locations())
        cost, no_room = self.media_cost(s, bool(not bad and self.plan and self.plan.get("for") == self.key(s)))
        self.media_said.setText(cost)
        C.tone(self.media_said, self.ctx.theme, "error" if no_room else "text" if s["copy"] else "warn")
        bad = bad or no_room
        if bad:
            self.said.setText(bad)
        elif self.look is not None and self.look.running():
            self.said.setText(TX.tr("Looking: {last}", last=self.look.last))
        elif self.plan and self.plan.get("for") == self.key(s):
            p = self.plan
            if not p["clips"] and not p["sequences"]:
                self.said.setText(TX.tr("Nothing to convert: the chosen bins hold no clips or sequences.") if s["what"] == "bins" else TX.tr("Nothing to convert: the project holds no clips or sequences."))
            else:
                size = f"{p['bytes'] / 1e9:,.0f}"
                self.said.setText(" · ".join([TX.tr("{files} files", files=f"{p['files']:,}"),
                                              TX.tr("{gb} GB copied into the library", gb=size) if s.get("copy") else TX.tr("{gb} GB used where they are", gb=size),
                                              TX.tr("{missing} missing", missing=p["missing"]),
                                              TX.tr("{clips} clips, {sequences} sequences in {bins} bins", clips=f"{p['clips']:,}", sequences=p["sequences"], bins=p["bins"])]))
        else:
            self.said.setText(TX.tr("Look first: it reads what the conversion would bring in (the first time on these folders it reads every media file's header, which takes a while)."))
        looked = (bool(self.plan) and self.plan.get("for") == self.key(s)
                  and bool(self.plan.get("clips") or self.plan.get("sequences")))
        self.look_button.setEnabled(not bad and not (self.look and self.look.running()))
        self.convert_button.setEnabled(not bad and looked)

    @staticmethod
    def key(s):
        """What a look was of: a look of other choices is looked at again."""
        return json.dumps([s["project"], s["roots"], s["what"], sorted(s["bins"]) if s["what"] == "bins" else []])

    # Choosing.

    def choose_project(self):
        from . import choosers
        got = choosers.folder(self.ctx, TX.tr("The Avid project's folder"), self.project.text() or "/mnt", over=self)
        if got:
            self.project.setText(got)
            self.project_changed()

    def project_changed(self):
        p = self.project.text().strip()
        if p and os.path.isdir(p):
            if not self.name.text().strip():
                self.name.setText(os.path.basename(os.path.normpath(p)))
            if p != self.s.get("project"):
                self.s["project"], self.s["bins"] = p, []
                self.show_roots(media_roots(p))
        self.check()

    def add_roots(self):
        from . import choosers
        have = [self.roots.item(i).text() for i in range(self.roots.count())]
        got = choosers.folders(self.ctx, TX.tr("Folders its media is in"), have[0] if have else self.project.text() or "/mnt", over=self)
        self.show_roots(have + [g for g in got if g not in have])

    def remove_roots(self):
        gone = {i.text() for i in self.roots.selectedItems()}
        self.show_roots([self.roots.item(i).text() for i in range(self.roots.count()) if self.roots.item(i).text() not in gone])

    def what_changed(self, value):
        self.s["what"] = value
        if value == "bins" and not self.s.get("bins"):
            QtCore.QTimer.singleShot(0, self.choose_bins)
        self.check()

    def choose_bins(self):
        p = self.project.text().strip()
        if not os.path.isdir(p):
            return
        box = BinsBox(self.ctx, avid_bins(p), set(self.s.get("bins") or []), self)
        if box.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.s["bins"] = box.chosen()
        self.check()

    def add_folder(self):
        from . import projects as P
        before = set((self.ctx.engine.projects().get("folders") or {}).values())
        P.add_folder(self.ctx)
        new = [p for p in (self.ctx.engine.projects().get("folders") or {}).values() if p not in before]
        self.fill_places(folder=new[0] if new else None, location=self.location.currentData())
        self.check()

    def add_location(self):
        from . import choosers
        got = choosers.folder(self.ctx, TX.tr("Where its library goes"), "/mnt", over=self)
        if not got:
            return
        base = "".join(c if c.isalnum() or c in "-_." else "-" for c in os.path.basename(got.rstrip("/")) or "media")
        have = self.locations()
        name = next((n for n, p in have.items() if os.path.realpath(p) == os.path.realpath(got)), None)
        if name is None:
            name, n = base, 2
            while name in have:
                name, n = f"{base}-{n}", n + 1
            self.ctx.engine.set_media_location(name, got)
        self.fill_places(folder=self.folder.currentData(), location=name)
        self.check()

    # Looking.

    def start_look(self):
        s = self.settings()
        if problem(s, self.locations()):
            return
        slug = "".join(c if c.isalnum() or c in "-_." else "_" for c in os.path.basename(os.path.normpath(s["project"])))[:80]
        args = ["plan", s["project"], "--out", os.path.join(WORK, f"plan-{slug}-shell")]
        for r in s["roots"]:
            args += ["--media", r]
        if s["what"] == "bins":
            for b in s["bins"]:
                args += ["--bin", b]
        self.look = Conversion(self.ctx.shell, "look", args)
        self.ctx.shell.avid_conversion = self.look
        self.look.said.connect(lambda _t: self.check())
        self.look.ended.connect(lambda done, k=self.key(s): self.looked(done, k))
        self.check()

    def looked(self, done, key):
        if done and done.get("done") == "plan":
            self.plan = {**done, "for": key}
        else:
            self.plan = None
            why = self.look.error if self.look else ""
            self.said.setText(TX.tr("Looking stopped: {why}", why=why or self.look.last) if self.look else TX.tr("Looking stopped: it stopped"))
        if self.ctx.shell.avid_conversion is self.look:
            self.ctx.shell.avid_conversion = None
        self.look = None
        if self.plan:
            self.check()

    def reject(self):
        if self.look is not None:
            self.look.stop()
        super().reject()


def last(engine):
    return dict(engine.preferences(LAST).get(LAST) or {})


@action("avid.convert", "Convert an Avid project…")
def convert(ctx):
    """Bring an Avid project into editbrain: where its project and media are, what of it,
    where the editbrain project and its library go, and whether its files are transcribed
    and read for faces. Look says what it would bring in; Convert does it in the
    background. The Avid project and media are only read."""
    shell = ctx.shell
    running = getattr(shell, "avid_conversion", None)
    if running is not None and running.running():
        raise RuntimeError(TX.tr("a conversion is under way ({what}): one at a time", what=running.short()))
    box = ConvertBox(ctx, last(ctx.engine))
    if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    s = box.settings()
    ctx.engine.set_preference(LAST, {k: v for k, v in s.items() if k != "name"})
    return start(ctx, s, box.plan["plan"])


def start(ctx, s, plan):
    """The conversion of `plan` (the look's), into the project `s` names."""
    from . import projects as P
    from . import words as W
    shell = ctx.shell
    if s["transcribe"]:
        folder, why = W.transcription_tools(ctx.engine)
        if not folder:
            from . import transcribe_setup as TSU
            stops = TSU.blockers()
            choice = shell.ask(TX.tr("The transcriber isn't set up on this machine ({why}). It can't be installed now: {stops}.", why=why, stops="; ".join(stops)) if stops
                               else TX.tr("The transcriber isn't set up on this machine ({why}). editbrain can install it in {folder} (about 6 GB).", why=why, folder=TSU.FOLDER),
                               {**({} if stops else {"install": TX.tr("Set it up and convert")}), "without": TX.tr("Convert without transcribing")})
            if choice is None:
                return None
            if choice == "install":
                TSU.start(shell, then=lambda: W.transcribe_ingested(ctx.engine))
            else:
                s = {**s, "transcribe": False}
    if s["faces"]:
        from . import faces as F
        ok, why = F.ready()
        if not ok:
            choice = shell.ask(TX.tr("Faces can't be found on this machine yet ({why}).", why=why), {"without": TX.tr("Convert without finding faces")})
            if choice is None:
                return None
            s = {**s, "faces": False}
    path = P.file_for(s["folder"], s["name"])
    with P.opening(shell, path):
        ctx.engine.open_project(path)
        P.opened(ctx, path)
    args = ["convert", plan, "--project", path, "--socket", ctx.engine.path, "--location", s["location"],
            "--transcribe", "yes" if s["transcribe"] else "no", "--faces", "yes" if s["faces"] else "no"] + (["--copy"] if s.get("copy") else [])
    c = Conversion(shell, "convert", args)
    shell.avid_conversion = c
    c.ended.connect(lambda done: converted(shell, c, done))
    shell.say(TX.tr("Converting into {name} in the background (the activity indicator shows how far)", name=P.name_of(path)))
    return path


def converted(shell, c, done):
    if done and done.get("done") == "convert":
        report = done.get("report") or ""
        if shell.ask(TX.tr("The Avid project is converted ({files} files in, {failed} failed). The report says what came over and what was left out.",
                           files=f"{done.get('ingested', 0) + done.get('already', 0):,}", failed=done.get("failed", 0)),
                     {"report": TX.tr("Open the report")}) == "report" and report:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(report))
    else:
        c.failed = True
        shell.say(TX.tr("The conversion stopped: {why}", why=c.error or c.last))
