"""A row of buttons that needs no more room than its first button and a » at its end:
those that don't fit go into the »'s menu, each as it is (enabled or not, its own menu
for a menu button), so a panel of many buttons can be made narrow."""

from PySide6 import QtCore, QtWidgets
from editbrain import text as TX


class OverflowRow(QtWidgets.QWidget):
    SPACING = 6

    def __init__(self):
        super().__init__()
        self.items, self.trailing = [], []
        self.gaps = {}  # a button -> the extra room before it (between groups of buttons)
        self.off = set()  # buttons not wanted now (set_shown), in neither the row nor the »
        self.more = QtWidgets.QToolButton(self, text="»")
        self.more.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.more.setToolTip(TX.tr("More: the buttons there is no room for"))
        self.more.setMenu(QtWidgets.QMenu(self.more))
        self.more.menu().aboutToShow.connect(self.fill_more)
        self.more.hide()
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)

    def add(self, w, trailing=False, gap=0):
        """A button into the row (`gap`: extra room before it, setting a group apart);
        trailing ones keep to its right end and never overflow."""
        w.setParent(self)
        if gap:
            self.gaps[w] = gap
        (self.trailing if trailing else self.items).append(w)
        self.updateGeometry()
        self.place()
        return w

    def set_shown(self, w, on):
        """Whether a button is wanted at all now (in place of its setVisible, which the
        row sets as room allows)."""
        (self.off.discard if on else self.off.add)(w)
        self.updateGeometry()
        self.place()

    def wanted(self, ws):
        return [w for w in ws if w not in self.off]

    def _height(self):
        return max([w.sizeHint().height() for w in self.items + self.trailing + [self.more]])

    def sizeHint(self):
        ws = [w.sizeHint().width() + self.gaps.get(w, 0) for w in self.wanted(self.items + self.trailing)]
        return QtCore.QSize(sum(ws) + self.SPACING * max(0, len(ws) - 1), self._height())

    def minimumSizeHint(self):
        ws = [w.sizeHint().width() for w in self.wanted(self.trailing)] + [self.more.sizeHint().width()]
        return QtCore.QSize(sum(ws) + self.SPACING * (len(ws) - 1), self._height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.place()

    def showEvent(self, e):
        super().showEvent(e)
        self.place()

    def place(self):
        h = self.height() or self._height()
        right = self.width()
        for w in self.off:
            w.setVisible(False)
        for w in reversed(self.wanted(self.trailing)):
            sw = w.sizeHint().width()
            right -= sw
            w.setGeometry(right, 0, sw, h)
            right -= self.SPACING + self.gaps.get(w, 0)
        items = self.wanted(self.items)
        widths = [w.sizeHint().width() + self.gaps.get(w, 0) for w in items]
        need = sum(widths) + self.SPACING * max(0, len(widths) - 1)
        room = right if need <= right else right - self.more.sizeHint().width() - self.SPACING
        x, fits = 0, True
        for w, sw in zip(items, widths):
            fits = fits and x + sw <= room
            w.setVisible(fits)
            if fits:
                g = self.gaps.get(w, 0) if x else 0
                w.setGeometry(x + g, 0, sw - self.gaps.get(w, 0), h)
                x += g + sw - self.gaps.get(w, 0) + self.SPACING
        hidden = need > right
        self.more.setVisible(hidden)
        if hidden:
            mw = self.more.sizeHint().width()
            self.more.setGeometry(max(x, right - mw), 0, mw, h)

    def overflowing(self):
        """The buttons in the » menu now."""
        return [w for w in self.wanted(self.items) if not w.isVisibleTo(self)]

    def fill_more(self):
        m = self.more.menu()
        m.clear()
        for w in self.overflowing():
            if w in self.gaps and not m.isEmpty():  # a group apart in the row: apart here too
                m.addSeparator()
            if isinstance(w, QtWidgets.QToolButton) and w.menu() is not None:
                q = w.menu().menuAction()  # by its action: added as a menu it becomes this menu's in Python
                q.setText(w.text())
                m.addAction(q)
            else:
                a = m.addAction(w.text(), w.click)
                a.setEnabled(w.isEnabled())
                a.setToolTip(w.toolTip())
                if w.isCheckable():  # a choice: ticked as the button is
                    a.setCheckable(True)
                    a.setChecked(w.isChecked())
        m.setToolTipsVisible(True)


class FlowLayout(QtWidgets.QLayout):
    """Widgets side by side that go on to the next line when there is no more room, as
    words do: a row of chips, buttons or fields that never holds its panel wider than its
    widest one. A drop-in for a QHBoxLayout row: addWidget(w, stretch) (a stretch, or a
    field that expands, as a search box does, takes its line's room to spare),
    addStretch() (what follows on its line pushed right), addSpacing(px), addLayout."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self.items = []
        self.stretch = {}  # an item -> its stretch
        self.gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def setSpacing(self, spacing):
        self.gap = spacing

    def spacing(self):
        return self.gap

    def addItem(self, item):
        self.items.append(item)

    def addWidget(self, w, stretch=0, alignment=None):
        super().addWidget(w)
        if stretch:
            self.stretch[self.items[-1]] = stretch

    def addStretch(self, stretch=1):
        item = QtWidgets.QSpacerItem(0, 0, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        self.addItem(item)
        self.stretch[item] = stretch or 1

    def addSpacing(self, size):
        self.addItem(QtWidgets.QSpacerItem(int(size), 0, QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Minimum))

    def addLayout(self, layout, stretch=0):
        self.addChildLayout(layout)
        self.addItem(layout)
        if stretch:
            self.stretch[layout] = stretch

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        if 0 <= i < len(self.items):
            it = self.items.pop(i)
            self.stretch.pop(it, None)
            return it
        return None

    def expandingDirections(self):
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QtCore.QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, apply=True)
        # Wrapped onto more lines (or fewer) at this width: its minimum height changes, so
        # the layout holding it asks again, after this arranging (the Transcript panel's
        # rows drew over each other when it was narrow and short).
        h = self.heightForWidth(rect.width())
        if h != getattr(self, "_min_h", None):
            self._min_h = h
            QtCore.QTimer.singleShot(0, self.invalidate)

    def sizeHint(self):
        # As wide as all on one line, as tall as that: a row's own size when there is room.
        m = self.contentsMargins()
        shown = [it for it in self.items if not self.hidden(it)]
        w = sum(it.sizeHint().width() for it in shown) + self.gap * max(0, len(shown) - 1)
        h = max([it.sizeHint().height() for it in shown] or [0])
        return QtCore.QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def minimumSize(self):
        size = QtCore.QSize()
        for it in self.items:
            if not self.hidden(it):
                size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        size = size + QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        # As tall as its lines at the width it was given: the rows below never drawn over.
        return QtCore.QSize(size.width(), max(size.height(), getattr(self, "_min_h", None) or 0))

    @staticmethod
    def hidden(it):
        return it.widget() is not None and it.widget().isHidden()

    def grows(self, it):
        if it in self.stretch:
            return True
        w = it.widget()  # a field that expands (a search box) takes its line's room to spare
        P = QtWidgets.QSizePolicy.Policy
        return isinstance(w, QtWidgets.QLineEdit) and w.sizePolicy().horizontalPolicy() in (P.Expanding, P.MinimumExpanding)

    def arrange(self, rect, apply):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        room = max(1, r.width())
        lines, cur, x = [], [], 0
        for it in self.items:
            if self.hidden(it):
                continue
            w = min(it.sizeHint().width(), room)
            spacer = it.spacerItem() is not None
            if cur and not spacer and x + w > room:
                lines.append(cur)
                cur, x = [], 0
            if not cur and spacer:
                continue  # a line never starts with a gap
            cur.append((it, w))
            x += w + self.gap
        if cur:
            lines.append(cur)
        y = r.y()
        for line in lines:
            while line and line[-1][0].spacerItem() is not None and line[-1][0] not in self.stretch:
                line.pop()  # nor ends with one
            used = sum(w for _, w in line) + self.gap * max(0, len(line) - 1)
            growing = [k for k, (it, _) in enumerate(line) if self.grows(it)]
            spare = max(0, room - used)
            add = {}
            if growing and spare:
                total = sum(self.stretch.get(line[k][0], 1) for k in growing)
                for k in growing:
                    add[k] = spare * self.stretch.get(line[k][0], 1) // total
            widths = [w + add.get(k, 0) for k, (_, w) in enumerate(line)]
            heights = [it.heightForWidth(w) if it.hasHeightForWidth() else it.sizeHint().height() for (it, _), w in zip(line, widths)]
            line_h = max(heights or [0])
            x = r.x()
            for (it, _), w, h in zip(line, widths, heights):
                if apply:
                    it.setGeometry(QtCore.QRect(x, y + (line_h - h) // 2, w, h))
                x += w + self.gap
            y += line_h + self.gap
        return max(0, y - self.gap - rect.y()) + m.bottom()


def narrow_combo(combo, chars=12):
    """A list (QComboBox) whose narrowest is about `chars` letters, not its longest item:
    it still widens to show them when there is room."""
    combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(chars)
    return combo
