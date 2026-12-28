"""Flow's Find: one search over words said, bins, people and shots, and markers and
notes (the engine's FindFootage), results grouped by kind, each a stretch of a clip that
drags onto the canvas as a loose card (FLOW_TAKE)."""

import json

from PySide6 import QtCore, QtWidgets
from editbrain import text as TX

F = 705600000
FLOW_TAKE = "application/x-editbrain-flow-take"  # a stretch of a clip: {"clip", "in", "dur"}
AROUND = 2 * F  # a marker's stretch: this much either side


def search(engine, text, sequence=0):
    """[(group title, [{"label", "clip", "in", "dur"}])] for `text`, groups with none left out."""
    return [(g["title"], g["rows"]) for g in engine.find_footage(text, sequence)]


class Results(QtWidgets.QTreeWidget):
    """Find's results, grouped by kind; a row drags onto the canvas as a loose card."""

    def __init__(self, ctx, groups):
        super().__init__()
        self.setWindowFlags(QtCore.Qt.WindowType.Popup)
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setRootIsDecorated(False)
        for title, rows in groups:
            g = QtWidgets.QTreeWidgetItem([f"{title} · {len(rows)}"])
            g.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            g.setFont(0, ctx.font("label"))
            self.addTopLevelItem(g)
            for r in rows:
                it = QtWidgets.QTreeWidgetItem([r["label"]])
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, r)
                g.addChild(it)
            g.setExpanded(True)
        if not groups:
            self.addTopLevelItem(QtWidgets.QTreeWidgetItem([TX.tr("Nothing found")]))

    def mimeData(self, items):
        md = QtCore.QMimeData()
        rows = [it.data(0, QtCore.Qt.ItemDataRole.UserRole) for it in items]
        rows = [r for r in rows if r]
        md.setData(FLOW_TAKE, json.dumps(rows).encode())
        return md

    def mimeTypes(self):
        return [FLOW_TAKE]

    def startDrag(self, actions):
        super().startDrag(actions)
        self.close()


def show(ctx, groups, under):
    """The results in a popup under widget `under`."""
    r = Results(ctx, groups)
    r.resize(max(360, under.width()), 360)
    r.move(under.mapToGlobal(QtCore.QPoint(0, under.height())))
    r.show()
    return r
