"""The Interchange panel: a sequence sent to another edit system, and another system's
cut brought in as a sequence.

Send: the sequence (the record monitor's to start, or any other read in), the format,
what that format carries and to whom, the record timecode it starts at, the tracks, and
the file. Formats: OTIO (Resolve, Avid 2025.6 on, Premiere's beta, Kdenlive, Hiero:
every track, transitions, markers, and editbrain's own notes so it comes back whole),
EDL (CMX 3600: any system, a picture cut and up to four sound tracks), FCP 7 XML
(Premiere, Resolve: tracks, transitions, links, levels and pan), AAF (Pro Tools, Media
Composer, Resolve: the cut with its sound carried as media for the mix, each clip's
level and pan with its track's mixed in). For an AAF, how the sound goes (inside it,
as WAV files beside it, or not at all) and its handles; both asked each time,
2 seconds of handles to start.

Bring in: a file (.otio, .edl, .xml, .fcpxml or .aaf), an EDL's frame rate (a list carries none), the new
sequence's name and the bin to put it in. The clips are found among the project's by
file, name or reel; one found nowhere is a red marker where it was.

What happened, below: the files written or the sequence made, and the report of what
the format could not carry or what was not found, each kind once with how many and
where. Open puts a made sequence in the record monitor; Show the folder opens where
files went; Copy the missing list puts the missing clips' files on the clipboard.

The work is the actions interchange.export and interchange.import (editbrain_shell/
interchange.py), which scripts and the Assistant use too."""

import os
import sys

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import interchange as _interchange  # noqa: F401  (its actions)
from editbrain_shell import help as H
from editbrain_shell.interchange import files_text, report_lines
from editbrain_shell.overflow import narrow_combo

# (format, label, extension, who reads it, what it carries, ready)
FORMATS = [
    ("otio", TX.tr_later("OTIO (OpenTimelineIO)"), "otio", TX.tr_later("Resolve, Avid 2025.6 and later, Premiere (beta), Kdenlive, Hiero, RV"),
     TX.tr_later("Every track, cuts and dissolves, markers, each clip's file and timecode. Levels, pan, keyframes and picture settings ride along "
     "in editbrain's own notes: editbrain reads them back, other systems ignore them."), True),
    ("edl", TX.tr_later("EDL (CMX 3600)"), "edl", TX.tr_later("every edit system, color suite and online"),
     TX.tr_later("The picture cut of each picture track (one list each) with up to four sound tracks beside V1: cuts, dissolves, reels, "
     "clip names and file names in comments, markers as locators. No levels, keyframes or effects."), True),
    ("xml", TX.tr_later("FCP 7 XML (Final Cut Pro 7, Premiere)"), "xml", TX.tr_later("Premiere, Resolve, Final Cut Pro 7, Lightworks"),
     TX.tr_later("Every track, cuts and dissolves, linked picture and sound, markers, each clip's file and timecode, and each sound clip's "
     "level and pan. No keyframes, picture settings or color."), True),
    ("fcpxml", TX.tr_later("FCPXML (Final Cut Pro)"), "fcpxml", TX.tr_later("Final Cut Pro, Resolve"),
     TX.tr_later("Every track, the first picture track as Final Cut's primary storyline and the others connected to it, dissolves on the "
     "first picture track, markers, each clip's file and timecode. No levels, keyframes, picture settings or color."), True),
    ("aaf", TX.tr_later("AAF (Pro Tools, Avid)"), "aaf", TX.tr_later("Pro Tools, Media Composer, Resolve and Fairlight"),
     TX.tr_later("Every track, cuts and dissolves, markers, and the sound itself with handles for the mix, each clip's level and pan as "
     "you hear them. Picture goes by file, reel and timecode, for the other system to link."), True),
    ("ale", TX.tr_later("ALE (Avid Log Exchange)"), "ale", TX.tr_later("Media Composer, Resolve, dailies and color systems"),
     TX.tr_later("A log of the clips the cut uses, each once: name, tape, start, end and duration of the whole clip, its tracks and file. "
     "Not the cut itself: send it beside an EDL."), True),
]
# How an AAF's sound goes: (label, value, what it means).
SOUNDS = [(TX.tr_later("Inside the AAF"), "embed", TX.tr_later("One file to send: the sound clips' media, with handles, inside the AAF")),
          (TX.tr_later("WAV files beside it"), "beside", TX.tr_later("The sound clips' media as Broadcast WAVs in a folder next to the AAF, which links to them")),
          (TX.tr_later("Not carried"), "link", TX.tr_later("No media: sound refers to its files by path and timecode, as picture does"))]
FORMAT = {f[0]: f for f in FORMATS}
# An EDL's frame rates: (label, num, den).
RATES = [("23.976", 24000, 1001), ("24", 24, 1), ("25", 25, 1), ("29.97", 30000, 1001), ("30", 30, 1),
         ("50", 50, 1), ("59.94", 60000, 1001), ("60", 60, 1)]


def sequences(e):
    """[(id, name)] of the project's sequences, by name (from the project's index: none read)."""
    try:
        got = e.sequence_names()
    except Exception:  # noqa: BLE001
        return []
    return sorted(((s["id"], s.get("name") or f"sequence {s['id']}") for s in got), key=lambda s: s[1].lower())


def bins(e):
    """[(id, name)] of the project's bins, by name."""
    try:
        objs = e.objects(kinds=["editbrain.bin"])
    except Exception:  # noqa: BLE001
        return []
    objs = [o for o in objs if not (o.get("props") or {}).get("editbrain.scene_of")]  # a scene's takes (the Page's): no bin
    return sorted(((o["id"], (o.get("props") or {}).get("editbrain.name") or TX.tr("Bin")) for o in objs), key=lambda b: b[1].lower())


@registry.panel("interchange", "Interchange")
class Interchange(registry.Panel):

    def build(self):
        self.last = None  # the last answer: ("export" | "import", what the engine said)
        root = self.root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        intro = QtWidgets.QLabel(TX.tr("Send a sequence to another edit system, or bring one's cut in as a sequence."))
        intro.setWordWrap(True)
        outer.addWidget(intro)

        # Send.
        send = QtWidgets.QGroupBox(TX.tr("Send"))
        form = QtWidgets.QFormLayout(send)
        row = QtWidgets.QHBoxLayout()
        self.sequence = narrow_combo(QtWidgets.QComboBox())
        self.sequence.setToolTip(TX.tr("The sequence to send: the record monitor's to start"))
        self.sequence.currentIndexChanged.connect(self.sequence_changed)
        self.picked = False  # a sequence chosen by hand: kept when the record monitor's changes
        self.sequence.activated.connect(lambda *_: setattr(self, "picked", True))
        self.record_seen = None
        row.addWidget(self.sequence, 1)
        again = QtWidgets.QToolButton()
        again.setText("↻")
        again.setToolTip(TX.tr("Read the sequences again (the record monitor's first)"))
        again.clicked.connect(self.fill_sequences)
        row.addWidget(again)
        form.addRow(TX.tr("Sequence"), row)
        self.format = narrow_combo(QtWidgets.QComboBox())
        for key, label, *_rest, ready in FORMATS:
            self.format.addItem(TX.tr(label), key)
            if not ready:
                item = self.format.model().item(self.format.count() - 1)
                item.setEnabled(False)
        self.format.currentIndexChanged.connect(self.format_changed)
        form.addRow(TX.tr("Format"), self.format)
        self.carries = QtWidgets.QLabel()
        self.carries.setWordWrap(True)
        self.carries.setStyleSheet("color: palette(placeholder-text);")
        self.carries.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Minimum)
        self.carries.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        form.addRow("", self.carries)
        tc = QtWidgets.QHBoxLayout()
        self.start_tc = QtWidgets.QLineEdit("01:00:00:00")
        self.start_tc.setInputMask("99:99:99:99")
        self.start_tc.setToolTip(TX.tr("The record timecode of the sequence's first frame, as the other system will show it"))
        tc.addWidget(self.start_tc)
        self.drop = QtWidgets.QCheckBox(TX.tr("Drop-frame"))
        self.drop.setToolTip(TX.tr("Count timecode drop-frame (29.97 and 59.94 only)"))
        tc.addWidget(self.drop)
        tc.addStretch(1)
        form.addRow(TX.tr("Starts at"), tc)
        self.tracks = QtWidgets.QListWidget()
        self.tracks.setFlow(QtWidgets.QListView.Flow.LeftToRight)
        self.tracks.setWrapping(True)
        self.tracks.setFixedHeight(self.tracks.fontMetrics().height() + 16)
        self.tracks.setToolTip(TX.tr("The tracks to send: untick those to leave out"))
        form.addRow(TX.tr("Tracks"), self.tracks)
        # An AAF's sound: how it goes, and its handles.
        srow = QtWidgets.QHBoxLayout()
        self.sound = narrow_combo(QtWidgets.QComboBox())
        for label, value, tip in SOUNDS:
            self.sound.addItem(TX.tr(label), value)
            self.sound.setItemData(self.sound.count() - 1, TX.tr(tip), QtCore.Qt.ItemDataRole.ToolTipRole)
        self.sound.setToolTip(TX.tr("How the sound goes with the AAF"))
        self.sound.currentIndexChanged.connect(self.sound_changed)
        srow.addWidget(self.sound)
        self.handles_label = QtWidgets.QLabel(TX.tr("Handles"))
        srow.addWidget(self.handles_label)
        self.handles = QtWidgets.QDoubleSpinBox()
        self.handles.setRange(0.0, 60.0)
        self.handles.setDecimals(1)
        self.handles.setSingleStep(0.5)
        self.handles.setValue(2.0)
        self.handles.setSuffix(" s")
        self.handles.setToolTip(TX.tr("Media either side of each sound clip, for the mixer to trim and fade into"))
        srow.addWidget(self.handles)
        srow.addStretch(1)
        self.sound_label = QtWidgets.QLabel(TX.tr("Sound"))
        form.addRow(self.sound_label, srow)
        frow = QtWidgets.QHBoxLayout()
        self.out_path = QtWidgets.QLineEdit()
        self.out_path.setPlaceholderText(TX.tr("The file to write"))
        frow.addWidget(self.out_path, 1)
        choose = QtWidgets.QPushButton(TX.tr("Choose…"))
        choose.clicked.connect(self.choose_out)
        frow.addWidget(choose)
        form.addRow(TX.tr("File"), frow)
        self.send_button = QtWidgets.QPushButton(TX.tr("Send"))
        self.send_button.setProperty("kind", "primary")  # the one primary here (docs/design-guide.md)
        self.send_button.setDefault(True)
        self.send_button.clicked.connect(self.send)
        form.addRow("", self.send_button)
        outer.addWidget(send)

        # Bring in.
        bring = QtWidgets.QGroupBox(TX.tr("Bring in"))
        form2 = QtWidgets.QFormLayout(bring)
        irow = QtWidgets.QHBoxLayout()
        self.in_path = QtWidgets.QLineEdit()
        self.in_path.setPlaceholderText(TX.tr("An .otio, .edl, .xml, .fcpxml or .aaf file"))
        self.in_path.textChanged.connect(self.in_changed)
        irow.addWidget(self.in_path, 1)
        ichoose = QtWidgets.QPushButton(TX.tr("Choose…"))
        ichoose.clicked.connect(self.choose_in)
        irow.addWidget(ichoose)
        form2.addRow(TX.tr("File"), irow)
        self.rate = narrow_combo(QtWidgets.QComboBox())
        for label, num, den in RATES:
            self.rate.addItem(label, (num, den))
        self.rate.setToolTip(TX.tr("The frame rate the list was made at (a list doesn't say)"))
        self.rate_label = QtWidgets.QLabel(TX.tr("Frame rate"))
        form2.addRow(self.rate_label, self.rate)
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText(TX.tr("The file's own name"))
        form2.addRow(TX.tr("Name"), self.name)
        self.bin = narrow_combo(QtWidgets.QComboBox())
        form2.addRow(TX.tr("Put in"), self.bin)
        self.bring_button = QtWidgets.QPushButton(TX.tr("Bring in"))
        self.bring_button.setProperty("kind", "primary")  # the one primary here (docs/design-guide.md)
        self.bring_button.clicked.connect(self.bring_in)
        form2.addRow("", self.bring_button)
        outer.addWidget(bring)

        # What happened.
        self.result = QtWidgets.QLabel(TX.tr("Nothing sent or brought in yet."))
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(self.result)
        self.report = QtWidgets.QTreeWidget()
        self.report.setHeaderLabels([TX.tr("What it couldn't carry, or didn't find"), TX.tr("How many")])
        self.report.setRootIsDecorated(True)
        self.report.setAlternatingRowColors(True)
        self.report.setWordWrap(True)
        self.report.setUniformRowHeights(False)
        self.report.header().setStretchLastSection(False)
        self.report.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.report.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        outer.addWidget(self.report, 1)
        brow = QtWidgets.QHBoxLayout()
        self.open_button = QtWidgets.QPushButton(TX.tr("Open the sequence"))
        self.open_button.clicked.connect(self.open_made)
        self.folder_button = QtWidgets.QPushButton(TX.tr("Show the folder"))
        self.folder_button.clicked.connect(self.show_folder)
        self.copy_button = QtWidgets.QPushButton(TX.tr("Copy the missing list"))
        self.copy_button.setToolTip(TX.tr("The missing clips' names and files, a line each, to paste or to find them by"))
        self.copy_button.clicked.connect(self.copy_missing)
        for b in (self.open_button, self.folder_button, self.copy_button):
            b.setVisible(False)
            brow.addWidget(b)
        brow.addStretch(1)
        outer.addLayout(brow)

        H.tag(root, "panel/interchange")
        self.fill_sequences()
        self.fill_bins()
        self.format.setCurrentIndex(0)
        self.format_changed()
        self.in_changed()
        return root

    # Filling.

    def on_event(self, event):
        """The list follows the record monitor: its sequence shown and chosen when it
        changes (unless another was chosen by hand), names kept up to date."""
        try:
            record = self.ctx._shell.monitor_states["record"].sequence
        except Exception:  # noqa: BLE001
            return
        if record != self.record_seen or event.HasField("project"):
            self.fill_sequences()

    def fill_sequences(self):
        e = self.ctx.engine
        record = self.ctx._shell.monitor_states["record"].sequence
        if record != self.record_seen and not self.picked:
            keep = record
        else:
            keep = self.sequence.currentData() or record
        self.record_seen = record
        self.sequence.blockSignals(True)
        self.sequence.clear()
        for sid, name in sequences(e):
            self.sequence.addItem(TX.tr("{name}  (in the record monitor)", name=name) if sid == record else name, sid)
        i = self.sequence.findData(keep)
        self.sequence.setCurrentIndex(max(0, i))
        self.sequence.blockSignals(False)
        self.sequence_changed()

    def fill_bins(self):
        self.bin.clear()
        self.bin.addItem(TX.tr("No bin"), 0)
        for bid, name in bins(self.ctx.engine):
            self.bin.addItem(name, bid)

    def sequence_changed(self, *_):
        seq = self.sequence.currentData()
        self.tracks.clear()
        if not seq:
            self.send_button.setEnabled(False)
            return
        self.send_button.setEnabled(True)
        try:
            tl = self.ctx.engine.timeline(seq)
        except Exception:  # noqa: BLE001
            tl = {"tracks": []}
        tracks = sorted(tl.get("tracks") or [], key=lambda t: (t["kind"] != "Video", t.get("number", 0)))
        for t in tracks:
            it = QtWidgets.QListWidgetItem(t["label"])
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Checked if t.get("items") else QtCore.Qt.CheckState.Unchecked)
            it.setToolTip(t.get("name") or t["label"])
            self.tracks.addItem(it)
        rate = tl.get("rate") or [24000, 1001]
        drops = len(rate) == 2 and rate[1] == 1001 and round(rate[0] / rate[1]) in (30, 60)
        self.drop.setEnabled(drops)
        if not drops:
            self.drop.setChecked(False)
        self.suggest_out()

    def format_changed(self, *_):
        key = self.format.currentData()
        f = FORMAT.get(key)
        if f:
            self.carries.setText(TX.tr("Read by {who}.", who=TX.tr(f[3])) + "\n" + TX.tr(f[4]))
        aaf = key == "aaf"
        for w in (self.sound_label, self.sound, self.handles_label, self.handles):
            w.setVisible(aaf)
        self.sound_changed()
        self.suggest_out(force_ext=True)

    def sound_changed(self, *_):
        carried = self.sound.currentData() != "link"
        self.handles.setEnabled(carried)
        self.handles_label.setEnabled(carried)

    def suggest_out(self, force_ext=False):
        """A file to write: beside the last one, named for the sequence, with the format's
        extension."""
        f = FORMAT.get(self.format.currentData())
        if not f:
            return
        now = self.out_path.text().strip()
        name = self.sequence.currentText().split("  (in the record monitor)")[0] or "cut"
        try:
            safe = self.ctx.engine.check_file_name(name.strip() or "cut")["made"] or "cut"  # the names rule
        except Exception:  # noqa: BLE001
            safe = "cut"
        folder = os.path.dirname(now) if now else os.path.expanduser("~/Movies" if sys.platform == "darwin" else "~/Videos")
        if not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        if not now or force_ext or os.path.splitext(os.path.basename(now))[0] != safe:
            self.out_path.setText(os.path.join(folder, f"{safe}.{f[2]}"))

    def in_changed(self, *_):
        is_edl = self.in_path.text().strip().lower().endswith(".edl")
        self.rate.setVisible(is_edl)
        self.rate_label.setVisible(is_edl)
        self.bring_button.setEnabled(bool(self.in_path.text().strip()))
        if is_edl:
            # The record monitor's sequence's rate to start: the likeliest.
            seq = self.ctx._shell.monitor_states["record"].sequence
            try:
                r = self.ctx.engine.timeline(seq, end=0).get("rate") if seq else None
            except Exception:  # noqa: BLE001
                r = None
            if r:
                i = self.rate.findData((r[0], r[1]))
                if i >= 0:
                    self.rate.setCurrentIndex(i)

    # Choosing files.

    def choose_out(self):
        from editbrain_shell import choosers as CH
        f = FORMAT.get(self.format.currentData())
        start = self.out_path.text().strip() or os.path.expanduser("~/Movies" if sys.platform == "darwin" else "~/Videos")
        got = CH.file(self.ctx, TX.tr("Send to"), start, f"{TX.tr(f[1])} (*.{f[2]})", save=True)
        if got:
            if not got.lower().endswith("." + f[2]):
                got += "." + f[2]
            self.out_path.setText(got)

    def choose_in(self):
        from editbrain_shell import choosers as CH
        start = os.path.dirname(self.in_path.text().strip()) or os.path.expanduser("~")
        got = CH.file(self.ctx, TX.tr("Bring in"), start, "Cuts (*.otio *.edl *.xml *.fcpxml *.aaf);;OTIO (*.otio);;EDL (*.edl);;FCP 7 XML (*.xml);;FCPXML (*.fcpxml);;AAF (*.aaf)")
        if got:
            self.in_path.setText(got)

    # Doing it.

    def chosen_tracks(self):
        all_ = [self.tracks.item(i) for i in range(self.tracks.count())]
        on = [it.text() for it in all_ if it.checkState() == QtCore.Qt.CheckState.Checked]
        return [] if len(on) == len(all_) else on

    def send(self):
        path = self.out_path.text().strip()
        if not path:
            self.say_result(TX.tr("Say where to write it."), None)
            return
        if os.path.exists(path):
            ok = QtWidgets.QMessageBox.question(self.root, TX.tr("Send"), TX.tr("{file} is there already. Write over it?", file=os.path.basename(path)))
            if ok != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        args = {"sequence": self.sequence.currentData() or 0, "path": path, "format": self.format.currentData(),
                "start_timecode": self.start_tc.text(), "drop_frame": self.drop.isChecked(), "tracks": self.chosen_tracks()}
        if self.format.currentData() == "aaf":
            args["sound"] = self.sound.currentData()
            args["handles"] = self.handles.value()
            if args["sound"] != "link":
                self.say_result(TX.tr("Writing the AAF and its sound…"), None)
                QtWidgets.QApplication.processEvents()
        got = self.run("interchange.export", args)
        if got is not None:
            self.last = ("export", got)
            files = got.get("files") or []
            where = os.path.dirname(files[0]) if files else ""
            self.say_result(TX.tr("Sent {name} as {format}: {files}", name=self.sequence.currentText().split("  (")[0], format=got.get("format", "").upper(), files=files_text(files))
                            + ("\n" + TX.tr("in {where}", where=where) if where else ""), got.get("report"))

    def bring_in(self):
        path = self.in_path.text().strip()
        args = {"path": path, "name": self.name.text().strip(), "bin": self.bin.currentData() or 0}
        if path.lower().endswith(".edl"):
            args["rate"] = list(self.rate.currentData())
        got = self.run("interchange.import", args)
        if got is not None:
            self.last = ("import", got)
            missing = got.get("missing") or []
            self.say_result(TX.tr("Made a sequence of {file}: {placed} placed, {missing} not found (a red marker where each was)", file=os.path.basename(path), placed=got.get("placed", 0),
                                  missing=len(missing)) if missing
                            else TX.tr("Made a sequence of {file}: {placed} placed, every clip found", file=os.path.basename(path), placed=got.get("placed", 0)), got.get("report"))
            self.fill_sequences()

    def run(self, name, args):
        """An action run as the menus run one; its answer, or None if it was refused (the
        reason shown here as well as on the status line)."""
        try:
            return A.ACTIONS[name].fn(A.Context(self.ctx._shell, self.ctx._shell.focused_panel()), **args)
        except Exception as e:  # noqa: BLE001  (refused: said)
            self.say_result(f"Couldn't: {e}", None)
            self.ctx.say(TX.tr("Interchange: {problem}", problem=e))
            return None

    def say_result(self, text, report):
        self.result.setText(text)
        self.report.clear()
        lines = report_lines(report)
        for what, count, examples in lines:
            row = QtWidgets.QTreeWidgetItem([what, str(count)])
            row.setToolTip(0, what)
            for ex in examples:
                QtWidgets.QTreeWidgetItem(row, [ex, ""])
            if count > len(examples) and examples:
                QtWidgets.QTreeWidgetItem(row, [f"… and {count - len(examples)} more", ""])
            self.report.addTopLevelItem(row)
        if not lines and report is not None:
            self.report.addTopLevelItem(QtWidgets.QTreeWidgetItem([TX.tr("Everything carried"), ""]))
        kind, got = self.last or (None, {})
        self.open_button.setVisible(kind == "import" and bool(got.get("sequence")))
        self.folder_button.setVisible(kind == "export" and bool(got.get("files")))
        self.copy_button.setVisible(kind == "import" and bool(got.get("missing")))

    def open_made(self):
        kind, got = self.last or (None, {})
        if kind == "import" and got.get("sequence"):
            e = self.ctx.engine
            e.set_monitor("record")
            e.play_sequence(got["sequence"])
            e.pause()

    def show_folder(self):
        kind, got = self.last or (None, {})
        files = got.get("files") or []
        if files:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(files[0])))

    def missing_text(self):
        kind, got = self.last or (None, {})
        rows = got.get("missing") or [] if kind == "import" else []
        return "\n".join(f"{m.get('name', '')}\t{m.get('path') or m.get('reel') or ''}" for m in rows)

    def copy_missing(self):
        QtWidgets.QApplication.clipboard().setText(self.missing_text())
        self.ctx.say(TX.tr("The missing clips are on the clipboard"))
