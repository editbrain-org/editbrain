"""Sub-masters in the shell: the box that asks what to make, and what the timeline shows
and offers of one (docs/help/panels/timeline.md, Sub-masters). The engine makes them
(Render with sub_master); an item that is one has "editbrain.sub_master"."""

from PySide6 import QtWidgets

from editbrain import text as TX
from . import controls as C

PROP = "editbrain.sub_master"  # on a sub-master's item: {"name", "from", "to", "tracks", "made_of"}
PLACES = [("cut", TX.tr_later("On a new track above")), ("bin", TX.tr_later("In a bin only"))]


def is_one(item):
    return isinstance((item.get("props") or {}).get(PROP), dict)


class Box(QtWidgets.QDialog):
    """Make sub-master: its name, picture only or sound too, in the cut or a bin only."""

    def __init__(self, ctx, parent, name, what, tracks):
        super().__init__(parent)
        self.setWindowTitle(TX.tr("Make sub-master"))
        s = ctx.theme.size
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(s("space_5"), s("space_5"), s("space_5"), s("space_5"))
        lay.setSpacing(s("space_3"))
        lay.addWidget(C.dim(QtWidgets.QLabel(what)))
        self.name = QtWidgets.QLineEdit(name)
        self.name.setMinimumWidth(320)
        form = QtWidgets.QFormLayout()
        form.addRow(TX.tr("Name"), self.name)
        lay.addLayout(form)
        took = QtWidgets.QLabel(TX.tr("Takes the picture of {tracks}, the tracks turned on.", tracks=tracks))
        took.setWordWrap(True)
        lay.addWidget(took)
        self.sound = C.Toggle(ctx, TX.tr("Sound too, as a stereo mix"), False, lambda _on: None)
        lay.addWidget(self.sound)
        self.place = C.Segmented(ctx, [(k, TX.tr(t)) for k, t in PLACES], "cut", lambda _key: None)
        lay.addWidget(self.place)
        note = C.dim(QtWidgets.QLabel(TX.tr("Made in the sequence's own format, in the project's library. What it is made from stays as it is under it, so it can be made again after a change.")))
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(C.Button(ctx, TX.tr("Cancel"), on_click=self.reject, key=False))
        row.addWidget(C.Button(ctx, TX.tr("Make"), kind="primary", on_click=self.accept, key="Enter"))
        lay.addLayout(row)

    def values(self):
        return {"name": self.name.text().strip(), "sound": self.sound.isChecked(), "in_cut": self.place.value() == "cut"}


def ask(ctx, parent, name, what, tracks):
    """What to make, or None if canceled."""
    box = Box(ctx, parent, name, what, tracks)
    return box.values() if box.exec() == QtWidgets.QDialog.DialogCode.Accepted else None
