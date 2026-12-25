"""A bar of buttons as a panel: the monitors' row under source and record (the layout's
"monitor_buttons"), or any other a layout puts somewhere. Its buttons are its args'
"bar" (buttons.py says what a bar holds); a group holding only bars shows no tabs and is
as tall as its bar."""

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import buttons as B
from editbrain_shell import layout as L


@registry.panel("buttonbar", "Button bar")
class ButtonBar(registry.Panel):
    def build(self):
        shell = self.ctx._shell
        self.bar = B.Bar(shell, lambda: self.ctx.args.get("bar") or B.default_monitor_bar(), lambda c: self.ctx.set_args(bar=c), self._menu, B.default_monitor_bar,
                         monitor=self.ctx.panel.get("id") == L.MONITOR_BAR)
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(4, 3, 4, 3)
        h.addStretch(1)
        h.addWidget(self.bar, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        h.addStretch(1)
        return w

    def _menu(self, m):
        shell = self.ctx._shell
        m.addAction(TX.tr("Close the {panel}", panel=self.ctx.panel["title"].lower()), lambda: shell.close_in_place([self.ctx.panel["id"]]))

    def on_theme(self):
        self.bar.refit()
