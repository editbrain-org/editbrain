"""Export frames: the frame a monitor shows, or every marker's frame and the marked in
and out, saved as pictures without the Output panel (the engine's ExportFrames, a job in
the render queue). A small box asks the format, folder and size first, offering what was
used last; a script passes ask=False with what it wants.

Kept in the shell.export_frames preference as last used:
    {"format": "png" | "tiff" | "jpeg", "folder": "" (the output folder) | a folder,
     "size": "own" | [w, h]}"""

import os

from PySide6 import QtWidgets

from editbrain import text as TX
from . import choosers
from .actions import action

LAST = "shell.export_frames"
DEFAULTS = {"format": "png", "folder": "", "size": "own"}
FORMATS = {"png": "PNG (8-bit)", "tiff": "TIFF (16-bit)", "jpeg": "JPEG"}
FLICKS = 705600000


def last(e):
    return {**DEFAULTS, **(e.preferences(LAST).get(LAST) or {})}


def _what(ctx, monitor):
    """The monitor's state and what it plays: (state, {"sequence": id} or {"clip": id})."""
    role = monitor or ("source" if ctx.monitor().monitor == 2 else "record")
    m = ctx.monitor(role)
    if m.sequence:
        return m, {"sequence": m.sequence}
    if m.clip:
        return m, {"clip": m.clip}
    raise RuntimeError(TX.tr("the {role} monitor has nothing loaded", role=role))


class ExportBox(QtWidgets.QDialog):
    """Format, folder and size, with what will be saved said above them."""

    def __init__(self, ctx, title, said, settings, own_size):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx = ctx
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        form = QtWidgets.QFormLayout(self)
        what = QtWidgets.QLabel(said)
        what.setWordWrap(True)
        form.addRow(what)
        self.format = QtWidgets.QComboBox()
        for k, label in FORMATS.items():
            self.format.addItem(label, k)
        self.format.setCurrentIndex(max(0, self.format.findData(settings["format"])))
        form.addRow(TX.tr("Format"), self.format)
        row = QtWidgets.QHBoxLayout()
        self.folder = QtWidgets.QLineEdit(settings["folder"])
        self.folder.setPlaceholderText(TX.tr("The output folder"))
        choose = QtWidgets.QPushButton(TX.tr("Choose…"))
        choose.clicked.connect(self.choose)
        row.addWidget(self.folder, 1)
        row.addWidget(choose)
        form.addRow(TX.tr("Folder"), row)
        sizes = QtWidgets.QHBoxLayout()
        self.own = QtWidgets.QCheckBox(TX.tr("Its own ({width}×{height})", width=own_size[0], height=own_size[1]) if own_size else TX.tr("Its own"))
        self.width, self.height = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for b, v in ((self.width, 0), (self.height, 1)):
            b.setRange(2, 16384)
            b.setSingleStep(2)
            b.setValue(settings["size"][v] if isinstance(settings["size"], (list, tuple)) else (own_size or (1920, 1080))[v])
        self.own.setChecked(not isinstance(settings["size"], (list, tuple)))
        self.own.toggled.connect(self.check)
        sizes.addWidget(self.own)
        sizes.addWidget(self.width)
        sizes.addWidget(QtWidgets.QLabel("×"))
        sizes.addWidget(self.height)
        sizes.addStretch(1)
        form.addRow(TX.tr("Size"), sizes)
        self.problem = QtWidgets.QLabel()
        self.problem.setWordWrap(True)
        form.addRow(self.problem)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(TX.tr("Export"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        for w in (self.width, self.height):
            w.valueChanged.connect(self.check)
        self.folder.textChanged.connect(self.check)
        self.check()

    def choose(self):
        got = choosers.folder(self.ctx, TX.tr("Save frames in"), self.folder.text() or self.ctx.status().output_folder, over=self)
        if got:
            self.folder.setText(got)

    def check(self):
        for b in (self.width, self.height):
            b.setEnabled(not self.own.isChecked())
        f = self.folder.text().strip()
        bad = (TX.tr("The size is whole pairs of pixels: even on both sides.") if not self.own.isChecked() and (self.width.value() % 2 or self.height.value() % 2)
               else TX.tr("{f} is not a folder that is there.", f=f) if f and not os.path.isdir(f) else "")
        self.problem.setText(bad)
        self.problem.setVisible(bool(bad))
        self.ok.setEnabled(not bad)

    def values(self):
        return {"format": self.format.currentData(), "folder": self.folder.text().strip(),
                "size": "own" if self.own.isChecked() else [self.width.value(), self.height.value()]}


def _export(ctx, title, said, saving, monitor, frames, markers, marks, format, folder, size, ask):
    e = ctx.engine
    m, target = _what(ctx, monitor)
    given = {k: v for k, v in dict(format=format, folder=folder, size=size).items() if v is not None}
    s = {**last(e), **given}
    if ask:
        if ctx.shell.answers:  # a check answers the box: its settings, or None for Cancel
            got = ctx.shell.answers.pop(0)
            if got is None:
                return None
            s = {**s, **got}
        else:
            own = (m.canvas_width, m.canvas_height) if m.canvas_width else None
            box = ExportBox(ctx, title, said, s, own)
            if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return None
            s = box.values()
    size = tuple(s["size"]) if isinstance(s["size"], (list, tuple)) else None
    job = e.export_frames(**target, frames=frames, markers=markers, marks=marks, folder=s["folder"], format=s["format"], size=size)
    e.set_preference(LAST, s)
    ctx.shell.say(saving(s["folder"] or ctx.status().output_folder))
    return job


def _timecode(m, frame):
    num, den = m.rate_num or 25, m.rate_den or 1
    fps = -(-num // den)
    n = frame + m.timecode_start * num // (den * FLICKS)
    return f"{n // fps // 3600:02d}:{n // fps // 60 % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"


@action("frames.export_frame", "Export frame…")
def export_frame(ctx, monitor=None, format=None, folder=None, size=None, ask=True):
    """Save the frame a monitor shows (`monitor` "source" or "record", else the active
    one) as a picture: format "png", "tiff" or "jpeg"; folder (else the output folder);
    size [w, h] to fit it in, or "own". The box asks first, offering what was used last,
    unless ask is false. Named "<name> <timecode>"; returns the job's id."""
    m, _ = _what(ctx, monitor)
    at = _timecode(m, m.frame)
    return _export(ctx, TX.tr("Export frame"), TX.tr("The frame at {timecode}.", timecode=at),
                   lambda folder: TX.tr("Saving the frame at {timecode} in {folder} (the Output panel's queue shows it)", timecode=at, folder=folder), monitor, [m.frame], False, False, format, folder, size, ask)


@action("frames.export_marked", "Export marked frames…")
def export_marked(ctx, monitor=None, format=None, folder=None, size=None, ask=True):
    """Save every marker's frame and the marked in and out of what a monitor plays
    (`monitor` "source" or "record", else the active one) as pictures, one file each, as
    Export frame does."""
    e = ctx.engine
    m, target = _what(ctx, monitor)
    count = len(e.markers(**target)["markers"])
    mi, mo = e.marks(target.get("sequence") or target.get("clip"))
    marks = [x for x in (mi, mo) if x is not None]
    if not count and not marks:
        raise RuntimeError(TX.tr("no markers or marks to save frames at"))
    parts = ([TX.trn("{n} marker", "{n} markers", count)] if count else []) + ([TX.tr("the marked in and out") if len(marks) == 2 else TX.tr("the mark")] if marks else [])
    where = TX.tr("{first} and {second}", first=parts[0], second=parts[1]) if len(parts) == 2 else parts[0]
    return _export(ctx, TX.tr("Export marked frames"), TX.tr("The frames at {where}.", where=where),
                   lambda folder: TX.tr("Saving the frames at {where} in {folder} (the Output panel's queue shows it)", where=where, folder=folder), monitor, [], True, True, format, folder, size, ask)
