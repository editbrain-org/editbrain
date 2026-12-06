"""The Generate panel: making a shot or a still, and this session's makes under it.

A panel, never a dialog over the work (only warnings and
blocking questions are modal). Docked down the window's right, or a tab beside the
Assistant (generate_ui.panel). The form is generate_ui.MakeBox: what to make, a shot or a
still, the model (this machine's and the services' with a key kept), length, seed, the
frame to start from, cut it in, what it costs and where it comes in; Make makes it and the
form stays, to change and make again. Under it the session's makes (generate_ui.JobsBox),
followed as they go."""

from PySide6 import QtCore, QtWidgets

from editbrain import registry


@registry.panel("generate", "Generate")
class GeneratePanel(registry.Panel):
    def build(self):
        from editbrain_shell import generate_ui as GU
        self.shell = self.ctx._shell
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.form = GU.MakeBox(self.shell, "video")
        scroll.setWidget(self.form)
        split.addWidget(scroll)
        self.jobs = GU.JobsBox(self.shell)
        split.addWidget(self.jobs)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        lay.addWidget(split)
        return w  # the list redraws itself (JobsBox.tick) and when a make ends
