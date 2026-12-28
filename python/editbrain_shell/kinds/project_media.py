"""The Project media tab (docs/projects-and-media.md, Project media): the open project's
media, as the engine's GetProjectMedia says it, in a tab beside the bins shown only when
asked (Bin ▸ Project media). A head says the project's own library (its parts and their
sizes, what it uses where it lies, other libraries it uses) and the last file check, with
Check files; notices of files put in its folder by hand (Take them in…) and of files it
plays where they lie (Bring into the library…); under it a row for each file: its picture and sound, length, when it came in,
where this project uses it, its transcript and faces. Files dragged onto a bin become
clips there. The right-click has the media commands (Transcribe, Find faces, Move to
library…, Move to Trash…), each run on the chosen files. It reads on a thread, and reads
again as files come in or transcripts finish; it works nothing out."""

import datetime
import json
import os
import threading

import shiboken6
from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import menus as M

MEDIA_MIME = "application/x-editbrain-media"  # as kinds/bins.py takes it: [{"key", "name"}]
KEY = QtCore.Qt.ItemDataRole.UserRole
SORT = QtCore.Qt.ItemDataRole.UserRole + 1
COLUMNS = (TX.tr_later("Name"), TX.tr_later("Picture · sound"), TX.tr_later("Length"), TX.tr_later("Added"), TX.tr_later("Used in"), TX.tr_later("Transcript"), TX.tr_later("Faces"), TX.tr_later("Other projects"))
OTHERS = len(COLUMNS) - 1
TRANSCRIPT = COLUMNS.index("Transcript")
FACES = COLUMNS.index("Faces")


def gb(n):
    return f"{n / 1e9:,.0f} GB" if n >= 1e9 else f"{n / 1e6:,.0f} MB"


def picture_sound(m):
    pic = f"{m['width']}×{m['height']} {int(m['rate_num']) / int(m['rate_den']):.3g}p" if int(m.get("frames") or 0) and int(m.get("rate_den") or 0) else "sound"
    n = int(m.get("audio_tracks") or 0)
    return pic + (f" · {n} ch" if n and pic != "sound" else f" · {n} ch" if n else "")


def length(m):
    """Its length as h:mm:ss, and in seconds for sorting (picture only: sound has no frame count)."""
    frames, num, den = int(m.get("frames") or 0), int(m.get("rate_num") or 0), int(m.get("rate_den") or 0)
    if not frames or not num:
        return "", -1.0
    s = frames * den / num
    return f"{int(s // 3600)}:{int(s // 60 % 60):02}:{int(s % 60):02}", s


def when(stamp, today=None):
    """"today", "Nov 20", or "Nov 20, 2025" from the catalog's UTC stamp, in local time."""
    try:
        # fromisoformat, not strptime: strptime looks up the locale on every call, 2 s
        # for a project of 23,000 files.
        t = datetime.datetime.fromisoformat(stamp).replace(tzinfo=datetime.timezone.utc).astimezone()
    except (TypeError, ValueError):
        return ""
    today = today or datetime.date.today()
    if t.date() == today:
        return "today"
    # The day without a leading zero by hand: strftime's %-d is Linux's only (Windows refuses it).
    return f"{t.strftime('%b')} {t.day}" + ("" if t.year == today.year else f", {t.year}")


def transcript_words(m, job=None):
    """A file's Transcript cell: how its transcription goes (status's TranscribeJob), else
    what its transcript holds."""
    if job is not None:
        if job.state == "running":
            doing = job.stage or (TX.tr("finding who speaks") if job.speakers_only else TX.tr("transcribing"))
            pct = f" {job.progress * 100:.0f}%" if doing == "hearing the words" and 0.01 <= job.progress < 1 else ""
            return doing + pct
        return TX.tr("waiting to find speakers") if job.speakers_only else TX.tr("waiting to transcribe")
    if not m.get("transcribed"):
        return ""
    words = int(m.get("transcript_words") or 0)
    if not words:
        return TX.tr("no speech")
    text = TX.tr("{words} words", words=f"{words:,}")
    n = int(m.get("transcript_speakers") or 0)
    text += ", " + TX.trn("{n} speaker", "{n} speakers", n) if n else ""
    fixed = int(m.get("transcript_fixed") or 0)
    return text + (", " + TX.tr("{fixed} fixed", fixed=fixed) if fixed else "")


# The work band: each kind of work the project's files may still want, in the engine's
# counts (GetProjectMedia's summary "work"), with the command that does the rest.
WORK = (("transcripts", TX.tr_later("Transcripts"), "media.transcribe_not_done", TX.tr_later("Transcribe {files}"), "no_transcript"),
        ("faces", TX.tr_later("Faces"), "media.find_faces_not_done", TX.tr_later("Find faces in {files}"), "no_faces"),
        ("proxies", TX.tr_later("Proxies"), "project_media.make_proxies", TX.tr_later("Make {files}"), "no_proxies"),
        ("waveforms", TX.tr_later("Waveforms"), "project_media.make_waveforms", TX.tr_later("Make {files}"), "no_waveform"))
DONE_WORDS = {"transcripts": TX.tr_later("all transcribed"), "faces": TX.tr_later("all found"), "proxies": TX.tr_later("all made"), "waveforms": TX.tr_later("all made")}

# Show: which files the list shows. Each tests one file row by what the engine says of it.
SHOWS = (("all", TX.tr_later("All")), ("no_transcript", TX.tr_later("Not transcribed")), ("no_faces", TX.tr_later("No faces")), ("no_proxies", TX.tr_later("No proxies")),
         ("missing", TX.tr_later("Missing")), ("not_used", TX.tr_later("Not used")))


def shows(f, which):
    """Whether file row `f` (GetProjectMedia's) is among those `which` (a SHOWS key) picks."""
    m = f["media"]
    picture, sound = int(m.get("width") or 0) > 0, int(m.get("audio_tracks") or 0) > 0
    return {
        "all": True,
        "no_transcript": sound and not m.get("transcribed"),
        "no_faces": picture and not m.get("faces_found"),
        "no_proxies": picture and int(m.get("frames") or 0) > 1 and not m.get("proxies_made"),
        "no_waveform": sound and not m.get("peaks_made"),
        "missing": bool(f["missing"]),
        "not_used": not f["sequences"] and not f["bins"],
    }.get(which, True)


def faces_words(m, states):
    """A file's Faces cell: being found or waiting (`states`, faces.Jobs.states), found, or
    nothing for one with no picture or not looked at."""
    if not int(m.get("width") or 0):
        return ""
    return states.get(m.get("key")) or ("found" if m.get("faces_found") else "")


def face_states(shell):
    """The files being read for faces or waiting ({key: "finding" or "waiting"}), while any are."""
    from editbrain_shell import faces
    j = faces.jobs(shell)
    return j.states()[0] if j.busy() else {}


def checked_words(s):
    c = s.get("checked")
    files = f"{s.get('files', 0):,} file{'s' if s.get('files', 0) != 1 else ''}"
    if not c:
        return TX.tr("{files} · not checked yet", files=files)
    stamp = c.get("at")
    if isinstance(stamp, (int, float)):  # the file check's own record: seconds since 1970
        stamp = datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    at = when(stamp)
    try:
        hm = datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        hm = ""
    gone = int(c.get("missing") or 0)
    if gone:
        return TX.tr("{files} · checked {at} {time}: {gone} missing", files=files, at=at, time=hm, gone=f"{gone:,}")
    return TX.tr("{files} · checked {at} {time}: all there", files=files, at=at, time=hm)


class Item(QtWidgets.QTreeWidgetItem):
    """A file's row, sorted by each column's value (length in seconds), not its words."""

    def __lt__(self, other):
        c = self.treeWidget().sortColumn() if self.treeWidget() is not None else 0
        a, b = self.data(c, SORT), other.data(c, SORT)
        if a is None or b is None or type(a) is not type(b):
            return self.text(c).lower() < other.text(c).lower()
        return a < b


class Table(QtWidgets.QTreeWidget):
    """The files: dragged onto a bin, the chosen become clips there."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly)
        self.setHeaderLabels([TX.tr(c) for c in COLUMNS])
        self.setSortingEnabled(True)
        self.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.itemDoubleClicked.connect(lambda *_: self.panel.make_clips())

    def mimeTypes(self):
        return [MEDIA_MIME]

    def mimeData(self, items):
        m = QtCore.QMimeData()
        m.setData(MEDIA_MIME, json.dumps([{"key": it.data(0, KEY), "name": it.text(0)} for it in items]).encode())
        return m

    def supportedDropActions(self):
        return QtCore.Qt.DropAction.CopyAction

    def contextMenuEvent(self, e):
        self.panel.files_menu(e.globalPos())


@registry.panel("project_media", "Project media")
class ProjectMedia(registry.Panel):
    TRANSCRIPT = TRANSCRIPT  # the Transcript column (for checks)
    keys = {"enter": "project_media.make_clips", "numenter": "project_media.make_clips", "delete": "media.trash"}

    def build(self):
        t = self.ctx.theme
        self.files, self.summary, self.others = [], {}, False
        self.asked = 0
        self.seen = None  # what in status would change the list: finished ingest jobs and transcripts
        self.transcribing = {}  # media key -> its TranscribeJob while waiting or running
        self.face_states = {}  # media key -> "finding" or "waiting", while faces are found
        self.row_of, self.look_of = {}, {}  # media key -> its row, and what it shows
        self.look = True  # look through the library's folder after the next read (opened, asked, a command run)
        self.looking = False
        self.strays, self.outside = [], {"files": 0, "places": [], "paths": []}
        self.aside = _Aside()
        self.aside.read.connect(self.got)
        self.aside.looked.connect(self.on_looked)
        self.again = QtCore.QTimer()
        self.again.setSingleShot(True)
        self.again.setInterval(800)
        self.again.timeout.connect(self.read)
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        m = int(t.size("space_3"))
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(m, m, m, m)
        hl.setSpacing(int(t.size("space_4")))
        words = QtWidgets.QVBoxLayout()
        words.setSpacing(int(t.size("space_1")))
        self.name = QtWidgets.QLabel("")
        CT.strong(self.name)
        self.parts = QtWidgets.QLabel("")
        self.parts.setWordWrap(True)
        CT.dim(self.parts)
        self.checked = QtWidgets.QLabel("")
        CT.dim(self.checked)
        for w in (self.name, self.parts, self.checked):
            words.addWidget(w)
        hl.addLayout(words, 1)
        self.check = CT.Button(self.ctx, TX.tr("Check files"), on_click=self.check_files, key=False)
        hl.addWidget(self.check, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        lay.addWidget(head)
        self.none = CT.Banner(self.ctx, TX.tr("No media yet"), TX.tr("Files ingested into this project's bins show here."), tone="info",
                              buttons=[(TX.tr("Ingest files into the bin…"), "bin.ingest", "secondary", False)])
        lay.addWidget(self.none)
        self.none.hide()
        # Files put in the library's folder by hand, and files it plays where they lie: said,
        # with taking or bringing them in offered (docs/design-guide.md, notices as Banners).
        self.strays_bar = CT.Banner(self.ctx, "", "", tone="warn", buttons=[(TX.tr("Take them in…"), "media.take_in", "primary")])
        self.strays_bar.hide()
        lay.addWidget(self.strays_bar)
        self.outside_bar = CT.Banner(self.ctx, "", "", tone="info", buttons=[(TX.tr("Bring into the library…"), "media.bring_in", "secondary")])
        self.outside_bar.hide()
        lay.addWidget(self.outside_bar)
        lay.addWidget(self.work_band(m))
        self.show_bar = QtWidgets.QWidget()
        sl = QtWidgets.QHBoxLayout(self.show_bar)
        sl.setContentsMargins(m, 0, m, m)
        sl.setSpacing(int(t.size("space_3")))
        show_label = QtWidgets.QLabel(TX.tr("Show"))
        CT.dim(show_label)
        sl.addWidget(show_label)
        self.showing = "all"
        self.show_choice = CT.Segmented(self.ctx, [(k, TX.tr(title)) for k, title in SHOWS], "all", lambda k: self.ctx.run("project_media.show", which=k))
        sl.addWidget(self.show_choice)
        self.shown_count = QtWidgets.QLabel("")
        CT.dim(self.shown_count)
        sl.addWidget(self.shown_count)
        sl.addStretch(1)
        lay.addWidget(self.show_bar)
        self.table = Table(self)
        lay.addWidget(self.table, 1)
        self.table.setColumnHidden(OTHERS, True)
        self.read()
        return root

    def work_band(self, m):
        """Each kind of work its files may still want: how many done, how many to do (a
        click shows those files), and a button doing the rest; while it goes, how far."""
        t = self.ctx.theme
        band = QtWidgets.QFrame()
        CT.fill(band, t, "raised")
        g = QtWidgets.QGridLayout(band)
        g.setContentsMargins(m, int(t.size("space_2")), m, int(t.size("space_2")))
        g.setHorizontalSpacing(int(t.size("space_4")))
        g.setVerticalSpacing(int(t.size("space_1")))
        self.work_rows = {}
        for r, (kind, title, command, _label, which) in enumerate(WORK):
            name = QtWidgets.QLabel(TX.tr(title))
            done = QtWidgets.QLabel("")
            CT.dim(done)
            left = CT.Button(self.ctx, "", kind="ghost", on_click=lambda _=False, w=which: self.ctx.run("project_media.show", which=w), key=False)
            CT.link(left, t)
            do = CT.Button(self.ctx, "", command=command, key=False) if command else None
            going = QtWidgets.QLabel("")
            CT.dim(going)
            g.addWidget(name, r, 0)
            g.addWidget(done, r, 1)
            g.addWidget(left, r, 2)
            if do is not None:
                g.addWidget(do, r, 3)
            g.addWidget(going, r, 4)
            self.work_rows[kind] = (done, left, do, going)
        g.setColumnStretch(4, 1)
        self.band = band
        return band

    def show_work(self):
        """The band from the engine's counts, and how far the work going on has got."""
        work = self.summary.get("work") or {}
        st = getattr(self.ctx._shell, "last_status", None)
        tr = list(st.transcribing) if st is not None else []
        from editbrain_shell import activity
        fj = getattr(self.ctx._shell, "face_jobs", None)
        live = {
            "transcripts": activity.transcribing_line(tr).split(": ", 1)[-1] if any(j.state in ("queued", "running") for j in tr) else "",
            "faces": activity.faces_line(fj).split(": ", 1)[-1] if fj is not None and fj.busy() else "",
            "proxies": "",
            "waveforms": "",
        }
        if st is not None and (st.proxy_maker.queued or st.proxy_maker.making):
            queued = f"{len(st.proxy_maker.queued) + (1 if st.proxy_maker.making else 0):,}"
            live["proxies"] = TX.tr("{files} queued (waiting while it plays)", files=queued) if st.proxy_maker.paused else TX.tr("{files} queued", files=queued)
        if st is not None and st.waveforms.left:
            left = f"{st.waveforms.left:,}"
            live["waveforms"] = TX.tr("{files} to go (waiting while it plays)", files=left) if st.waveforms.held else TX.tr("{files} to go", files=left)
        for kind, _title, _command, label, _which in WORK:
            done, left, do, going = self.work_rows[kind]
            w = work.get(kind) or {"done": 0, "left": 0}
            n = int(w["left"])
            done.setText(TX.tr("{files} done", files=f"{int(w['done']):,}"))
            left.setText(TX.tr("{files} to do", files=f"{n:,}") if n else TX.tr(DONE_WORDS[kind]))
            left.setEnabled(bool(n))
            now = live.get(kind, "")
            going.setText(now)
            if do is not None:
                do.setText(TX.tr(label, files=f"{n:,}"))
                do.setVisible(bool(n) and not now)
        self.band.setVisible(bool(self.files))

    @registry.panel_action("project_media.make_proxies", "Make the missing proxies of the project's files")
    def make_proxies(self):
        """Make every proxy the open project's picture files are missing (as listed here),
        at the size forced, else half, in the background; it pauses while the picture moves."""
        self.ctx.engine.make_proxies(project=True, missing=True)
        self.ctx.say(TX.tr("Making the missing proxies of the project's files"))
        self.again.start()

    @registry.panel_action("project_media.make_waveforms", "Make the missing waveforms of the project's files")
    def make_waveforms(self):
        """Make every waveform the open project's files with sound are missing (as listed
        here), in the background; it waits while the picture moves."""
        n = self.ctx.engine.make_waveforms(project=True).get("queued", 0)
        self.ctx.say(TX.trn("Making {files} waveform", "Making {files} waveforms", n, files=f"{n:,}") if n else TX.tr("Every file with sound has its waveform"))

    @registry.panel_action("project_media.show", "Show only some of the files")
    def show_only(self, which="all"):
        """Show only the files `which` picks: all, no_transcript, no_faces, no_proxies,
        no_waveform, missing or not_used."""
        self.showing = which if which in {k for k, _ in SHOWS} | {"no_waveform"} else "all"
        self.show_choice.set_value(self.showing)
        self.show_files()

    # Reading

    def read(self):
        """The project's media asked for on a thread (a big library on a NAS takes a while)."""
        self.asked += 1
        mine, path, others = self.asked, self.ctx.engine.path, self.others

        def ask():
            from editbrain.client import Engine
            try:
                got = Engine(path).project_media(others=others)
            except Exception as ex:  # noqa: BLE001
                got = ex
            try:
                self.aside.read.emit(mine, got)
            except RuntimeError:  # the tab closed meanwhile
                pass
        threading.Thread(target=ask, daemon=True, name="project media").start()

    def got(self, mine, got):
        if mine != self.asked or not shiboken6.isValid(self.name):
            return  # asked again since, or the tab closed while it was read
        if isinstance(got, Exception):
            self.ctx.say(TX.tr("Project media: {got}", got=got))
            return
        self.files, self.summary = got["files"], got["summary"]
        self.show_files()
        if self.look or self.strays:  # a read after ingest looks again only while strays are said
            self.look = False
            self.look_through()

    def look_through(self):
        """Files put in the library's folder by hand (TakeInMedia's dry run) and what it plays
        where it lies (GetOutside), asked on a thread: the engine lists the library's folder,
        seconds for a big one on a NAS, so not on every read."""
        lib = self.summary.get("library")
        if not lib:
            self.on_looked(None, [], {"files": 0, "places": [], "paths": []})
            return
        if self.looking:
            self.look = True  # looked again once this answers
            return
        self.looking = True
        path = self.ctx.engine.path

        def ask():
            from editbrain.client import Engine
            e = Engine(path)
            # Either refused (the library gone meanwhile, say) shows nothing found, and says
            # why in the shell log.
            from editbrain_shell import errors
            try:
                strays = list(e.take_in_media(lib, dry_run=True)["files"])
            except Exception as ex:  # noqa: BLE001
                errors.log(f"project media: what was put in the library's folder by hand not looked through: {ex}")
                strays = []
            try:
                outside = e.outside(lib)
            except Exception as ex:  # noqa: BLE001
                errors.log(f"project media: what the library uses where it lies not looked through: {ex}")
                outside = {"files": 0, "places": [], "paths": []}
            try:
                self.aside.looked.emit(lib, strays, outside)
            except RuntimeError:  # the tab closed meanwhile
                pass
        threading.Thread(target=ask, daemon=True, name="project media strays").start()

    def on_looked(self, lib, strays, outside):
        self.looking = False
        if lib != self.summary.get("library"):
            return
        self.strays, self.outside = strays, outside
        if outside["files"]:
            from editbrain_shell import moves
            self.outside_bar.text.setText(moves.outside_text(outside))
        self.outside_bar.setVisible(bool(outside["files"]))
        n = len(strays)
        if n:
            found = sum(1 for f in strays if f["from"])
            if found:
                text = TX.trn("{n} file in this library's folder was put there by hand and is not in it yet ({found} from another library).",
                              "{n} files in this library's folder were put there by hand and are not in it yet ({found} from another library).", n, found=found)
            else:
                text = TX.trn("{n} file in this library's folder was put there by hand and is not in it yet.",
                              "{n} files in this library's folder were put there by hand and are not in it yet.", n)
            self.strays_bar.text.setText(text)
        self.strays_bar.setVisible(bool(n))
        if self.look:
            self.look = False
            self.look_through()

    def on_event(self, event):
        if not event.HasField("status"):
            return
        st = event.status
        seen = (sum(1 for j in st.ingest if j.state == "done"), sum(1 for j in st.transcribing if j.state == "done"), st.session_open,
                # proxies: once they are all made (read again each one would be 23,000 rows a time)
                not (st.proxy_maker.queued or st.proxy_maker.making), not st.waveforms.left)
        if self.seen is not None and seen != self.seen:
            self.again.start()  # a file in, a transcript done: read again once things settle
        self.seen = seen
        going = {j.key: j for j in st.transcribing if j.state in ("queued", "running")}
        was = {k: (j.state, j.stage, round(j.progress, 2)) for k, j in self.transcribing.items()}
        if {k: (j.state, j.stage, round(j.progress, 2)) for k, j in going.items()} != was:
            touched = set(going) | set(self.transcribing)  # only these rows' cells change
            self.transcribing = going
            by_key = {f["media"]["key"]: f["media"] for f in self.files if f["media"]["key"] in touched}
            for k in touched & set(self.row_of):
                self.row_of[k].setText(TRANSCRIPT, transcript_words(by_key.get(k, {}), going.get(k)))
        states = face_states(self.ctx._shell)
        if states != self.face_states:  # faces being found: each file's cell as it goes
            if self.face_states and not states:
                self.again.start()  # the batch over: found, as the engine says, once read again
            touched = set(states) | set(self.face_states)  # only these rows' cells change
            self.face_states = states
            by_key = {f["media"]["key"]: f["media"] for f in self.files if f["media"]["key"] in touched}
            for k in touched & set(self.row_of):
                self.row_of[k].setText(FACES, faces_words(by_key.get(k, {}), states))
        if self.files:
            self.show_work()

    # Showing

    def show_files(self):
        s = self.summary
        lib = s.get("library")
        self.name.setText((TX.tr("{name}'s library", name=s["name"]) if s.get("name") else TX.tr("This project's library")) if lib else TX.tr("No library yet"))
        bits = []
        parts = s.get("parts") or []
        if parts:
            each = [f"{p.get('location') or os.path.basename((p.get('path') or '').rstrip('/'))} · {gb(int(p.get('bytes') or 0))}" for p in parts]
            each = [part if p.get("online", True) else TX.tr("{part} (not connected)", part=part) for p, part in zip(parts, each)]
            bits.append(TX.tr("{count} parts: {parts}", count=len(parts), parts=", ".join(each)) if len(parts) > 1 else ", ".join(each))
        out = s.get("outside") or []
        if out:
            bits.append(TX.tr("also uses, where it lies: {places}", places=", ".join(TX.tr("{place} · {files} files", place=os.path.basename(o["place"].rstrip("/")) or o["place"], files=f"{o['files']:,}") for o in out)))
        other = s.get("others") or []
        if other:
            bits.append(TX.tr("and other libraries' files: {libraries}", libraries=", ".join(f"{o['name']} · {o['files']:,}" for o in other)))
        self.parts.setText(" · ".join(bits))
        self.parts.setVisible(bool(bits))
        self.checked.setText(checked_words(s) if lib else "")
        self.check.setVisible(bool(lib))
        self.none.setVisible(not self.files)
        self.table.setVisible(bool(self.files))
        chosen = set(self.chosen_keys())
        states = face_states(self.ctx._shell)
        self.face_states = states
        t = self.ctx.theme
        # Only the files Show picks are made rows: hidden rows make QTreeWidget.clear()
        # quadratic (23,000 rows, all but one hidden, took 21 s to clear).
        want = {}
        for f in self.files:
            if not shows(f, self.showing):
                continue
            m = f["media"]
            used = list(f["sequences"]) + [b for b in f["bins"] if b not in f["sequences"]]
            ln, secs = length(m)
            texts = (f["name"], picture_sound(m), ln, when(m.get("added", "")), " · ".join(used) or TX.tr("not used"),
                     transcript_words(m, self.transcribing.get(m["key"])), faces_words(m, states), ", ".join(f["projects"]))
            tip = m.get("path", "") + ("\n" + TX.tr("Not found by the last file check") if f["missing"] else "") + ("" if f["own"] else "\n" + TX.tr("In another library ({library})", library=f["library"]))
            want[m["key"]] = (texts, secs, m.get("added", ""), tip, bool(f["missing"]), not used)
        self.table.setSortingEnabled(False)
        self.table.setUpdatesEnabled(False)
        if set(want) == set(self.row_of) and len(self.row_of) == self.table.topLevelItemCount():
            # The same files: only what changed is set (a transcript done among 23,000
            # files rebuilt them all, 2 s each time).
            for k, look in want.items():
                if self.look_of.get(k) != look:
                    self.dress(self.row_of[k], k, look, t)
        else:
            self.table.clear()
            self.row_of, self.look_of = {}, {}
            rows = []
            for k, look in want.items():
                it = Item(list(look[0]))
                self.dress(it, k, look, t)
                self.row_of[k] = it
                rows.append(it)
            self.table.addTopLevelItems(rows)  # all at once: a third quicker than one by one
            for k in chosen & set(want):
                self.row_of[k].setSelected(True)
        self.table.setUpdatesEnabled(True)
        self.table.setSortingEnabled(True)
        rows = want
        self.table.setColumnHidden(OTHERS, not self.others)
        self.show_bar.setVisible(bool(self.files))
        self.show_work()
        self.shown_count.setText("" if self.showing == "all" else f"{len(rows):,} of {len(self.files):,}")
        for c in range(len(COLUMNS)):
            self.table.resizeColumnToContents(c)

    def dress(self, it, key, look, t):
        """A row as `look` says: its texts, sort values, tip and colors."""
        texts, secs, added, tip, missing, unused = look
        for c, x in enumerate(texts):
            if it.text(c) != x:
                it.setText(c, x)
        it.setData(0, KEY, key)
        it.setData(2, SORT, secs)
        it.setData(3, SORT, added)
        it.setToolTip(0, tip)
        it.setForeground(0, t.color("warn") if missing else t.color("text"))
        it.setForeground(4, t.color("text_dim") if unused else t.color("text"))
        self.look_of[key] = look

    def chosen_keys(self):
        return [it.data(0, KEY) for it in self.table.selectedItems()]

    # Commands

    def check_files(self):
        lib = self.summary.get("library")
        self.ctx.run("media.check_files", library=lib or "")

    def files_menu(self, at):
        chosen = None if self.chosen_keys() else TX.tr("choose files")
        lib = self.summary.get("library") or ""
        m = M.Menu(self.ctx, "project_media", TX.tr("Project media"), help="panel/project_media")
        m.command("project_media.make_clips", why=chosen)
        m.sep()
        m.command("media.transcribe", why=chosen)
        m.command("media.cancel_transcribe")
        m.command("media.find_speakers", why=chosen)
        m.command("media.find_faces", why=chosen)
        m.command("media.delete_transcript", why=chosen)
        m.sep()
        m.command("media.move_to_library", TX.tr("Move to library…"), why=chosen)
        m.command("media.trash", TX.tr("Move to Trash…"), why=chosen)
        m.sep()
        self.library_commands(m, lib)
        m.exec(at)

    def library_commands(self, m, lib):
        none = None if lib else TX.tr("this project has no library yet")
        m.command("media.transcribe_not_done", why=none)
        m.command("media.find_faces_not_done", why=none)
        m.command("media.check_files", why=none, library=lib)
        m.command("media.take_in", TX.tr("Take in files put in its folder by hand…"), why=none, library=lib or None)
        m.command("media.bring_in", TX.tr("Bring in the files it uses where they lie…"),
                  why=none or (None if self.summary.get("outside") else TX.tr("every file of it is in its own folders")), library=lib or None)

    def more_menu(self, at):
        m = M.Menu(self.ctx, "project_media", TX.tr("Project media"), help="panel/project_media")
        m.command("project_media.others", checked=self.others)
        m.command("project_media.read_again")
        m.sep()
        lib = self.summary.get("library") or ""
        self.library_commands(m, lib)
        m.sep()
        m.command("media.gather", why=None if lib else TX.tr("this project has no library yet"),)
        m.command("library.rename_folders", TX.tr("Rename its folders to match…"), why=None if lib else TX.tr("this project has no library yet"), library=lib or None)
        m.exec(at)
        return True

    @registry.panel_action("project_media.others", "Show which other projects use each file")
    def show_others(self, on=None):
        """A column of the other projects using each file (from every project's summary:
        it takes longer to read). On or off (`on`), else the other way."""
        self.others = (not self.others) if on is None else bool(on)
        self.read()

    @registry.panel_action("project_media.make_clips", "Make clips in the bin used last")
    def make_clips(self):
        """A clip of each chosen file, named as its clip is, in the bin used last (PutInBin),
        as dragging them onto it does."""
        items = [{"key": it.data(0, KEY), "name": it.text(0)} for it in self.table.selectedItems()]
        if not items:
            return []
        sh = self.ctx._shell
        pid = sh.last_focused.get("bin") or next((p for p in sh.widgets if p.startswith("bin-")), None)
        host = sh.widgets.get(pid) if pid else None
        if host is None or host.instance is None:
            self.ctx.say(TX.tr("open a bin to make the clips in"))
            return []
        return host.instance.add_media(items)

    @registry.panel_action("project_media.read_again", "Read again")
    def read_again(self):
        """Read the project's media again (it reads again by itself as files come in and
        transcripts finish), and look through its library's folder again."""
        self.look = True
        self.read()


class _Aside(QtCore.QObject):
    """Hands the thread's answer to the shell's own thread."""
    read = QtCore.Signal(int, object)
    looked = QtCore.Signal(object, object, object)  # library, its strays, what it plays where it lies
