"""The keyframe button shared by the panels that key settings (the Inspector, the Titler)."""

from PySide6 import QtCore, QtGui, QtWidgets


class KeyButton(QtWidgets.QToolButton):
    """A setting's keyframe button: a circle, hollow, solid when the playhead is on one of
    its keys; gray when it can't key (several items chosen, or the playhead off it)."""

    def __init__(self, colour):
        super().__init__()
        self.colour = QtGui.QColor(colour)
        self.on_key = False
        self.has_keys = False
        self.setAutoRaise(True)
        self.setFixedSize(18, 18)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        c = self.colour if self.isEnabled() else self.palette().color(QtGui.QPalette.ColorRole.PlaceholderText)
        pen = QtGui.QPen(c, 1.5 if self.has_keys else 1.0)
        p.setPen(pen)
        p.setBrush(c if self.on_key else QtCore.Qt.BrushStyle.NoBrush)
        r = 4.5
        p.drawEllipse(QtCore.QPointF(self.width() / 2, self.height() / 2), r, r)
