"""The toolbar band: a strip right above the timeline, as wide as it, where the top and
side toolbars can be parked (their right-click menu's Put it, or the shell.toolbar_area
action). The layout has it only while a toolbar is parked there, and puts it back above
the timeline wherever that goes; it shows no tabs and is as tall as its toolbars."""

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain_shell import buttons as B


@registry.panel("toolband", "Toolbar band")
class ToolBand(registry.Panel):
    def build(self):
        self.held = []
        w = QtWidgets.QWidget()
        self.row = QtWidgets.QHBoxLayout(w)
        self.row.setContentsMargins(4, 0, 4, 0)
        self.row.setSpacing(12)
        self.row.addStretch(1)
        win = self.ctx._shell.windows[0] if self.ctx._shell.windows else None
        for tb in getattr(win, "toolbars", {}).values():
            if getattr(tb, "parked", False):
                self.hold(tb)
        return w

    def hold(self, tb):
        """Park toolbar tb here, after those parked already, lying along the band."""
        if tb in self.held:
            return
        tb.window_.removeToolBar(tb)
        tb.setOrientation(QtCore.Qt.Orientation.Horizontal)
        tb.setMovable(False)
        self.row.insertWidget(self.row.count() - 1, tb)
        self.held.append(tb)
        tb.show()
        self.fit()

    def fit(self):
        """The band's group as tall as its toolbars."""
        w = self.row.parentWidget()
        while w is not None and not hasattr(w, "fit_bars"):
            w = w.parentWidget()
        if w is not None:
            w.fit_bars()

    def let_go(self, tb):
        """Toolbar tb leaves the band (it is put at a window edge next)."""
        if tb in self.held:
            self.held.remove(tb)
            self.row.removeWidget(tb)
            self.fit()

    def close(self):
        # The toolbars outlive the band: back to their window's top edge until parked again.
        for tb in self.held:
            self.row.removeWidget(tb)
            tb.window_.addToolBar(B.AREAS["top"], tb)
        self.held = []
