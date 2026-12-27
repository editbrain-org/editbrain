"""The tool strip: down the main window's left, a button for each tool. Clicked, the tool
shows over the bin area (layout.bins_and_tools); clicked again, or Esc in it, the bins
come back. Bins at its top brings them back too. A button dragged out docks its tool
wherever it is dropped, as a panel's tab does, beside the bins to see both; the button
goes until the tool is dropped back on the strip (or on the Bins panel). Closed (its
chevron, its right-click, or Window ▸ Toolbars ▸ Tool strip), it shrinks to its chevron
alone, just wide enough for it, never gone, so there is always a way back: the chevron
opens it again (icons alone were hardly narrower). The dial for
background work goes to the status bar meanwhile. Any other panel among the tools (Help, a
script's panel) gets a button of its own, dragged out the same way."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX

from . import actions as A
from . import icons as I
from . import layout as L

# (panel kind, the action that shows it (its icon the strip's), the strip's name for it)
TOOLS = [
    ("mixer", "audio.mixer", TX.tr_later("Mixer")),
    ("inspector", "inspector.window", TX.tr_later("Inspector")),
    ("history", "window.history", TX.tr_later("Undo history")),
    ("colour", "colour.window", TX.tr_later("Color")),
    ("titler", "titler.window", TX.tr_later("Titler")),
    ("markers", "window.markers", TX.tr_later("Markers")),
    ("output", "output.window", TX.tr_later("Output")),
    ("transcript", "window.transcript", TX.tr_later("Transcript")),
    ("editlist", "window.editlist", TX.tr_later("Edit list")),
    ("pages", "window.page", TX.tr_later("Page")),
    ("performances", "window.performances", TX.tr_later("Performances")),
    ("people", "window.people", TX.tr_later("Characters")),
    ("tracking", "window.tracking", TX.tr_later("Tracking")),
    ("particles", "window.particles", TX.tr_later("Particles")),
]


TOOLS_ACTION = [(k, a) for k, a, _ in TOOLS]


class Label(QtWidgets.QWidget):
    """TOOLS written down the closed strip, top to bottom; a click opens the strip."""

    TEXT = TX.tr_later("TOOLS")

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        f = self.font()
        f.setBold(True)
        f.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, 130)
        self.setFont(f)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(TX.tr("Open the tool strip"))
        fm = self.fontMetrics()
        self.setFixedSize(fm.height() + 6, fm.horizontalAdvance(TX.tr(self.TEXT)) + 16)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setPen(self.strip.shell.theme.color("text_dim"))
        # Turned a quarter clockwise about the middle, then centered in the turned box.
        w, h = self.width(), self.height()
        p.translate(w / 2, h / 2)
        p.rotate(90)
        p.drawText(QtCore.QRectF(-h / 2, -w / 2, h, w), int(QtCore.Qt.AlignmentFlag.AlignCenter), TX.tr(self.TEXT))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.strip.chevron.trigger()


class ToolStrip(QtWidgets.QToolBar):
    def __init__(self, shell, window):
        super().__init__(TX.tr("Tools"))
        self.shell = shell
        self.setOrientation(QtCore.Qt.Orientation.Vertical)
        self.setMovable(False)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QtCore.QSize(22, 22))
        font = self.font()
        font.setPointSizeF(font.pointSizeF() * 0.8)
        self.setFont(font)
        self.buttons = {}
        self.extra = {}  # panel id -> its button: other panels among the tools
        self.compact = False  # closed: a rail of icons alone
        self.chevron = QtGui.QAction("«", self)
        self.chevron.triggered.connect(lambda _=False: A.run(A.Context(shell, shell.focused_panel()), "shell.tool_strip"))
        self.addAction(self.chevron)
        self.label = Label(self)
        self.label_action = self.addWidget(self.label)
        self.label_action.setVisible(False)
        self.show_chevron()
        self.bins = self.add("bins", TX.tr("Bins"), "shell.show_bins", self.bins_clicked)
        self.bins.setToolTip(self.tip("shell.show_bins"))
        self.addSeparator()
        for kind, action, name in TOOLS:
            b = self.add(kind, TX.tr(name), action, lambda k=kind, a=action: self.clicked(k, a))
            b.setToolTip(self.tip(action))
        window.across.insertWidget(0, self)
        self.setAcceptDrops(True)
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.pressed = None  # (kind, where) a button was pressed, to tell a drag from a click
        for kind, _, _ in TOOLS:
            self.widgetForAction(self.buttons[kind]).installEventFilter(self)
        self.refresh()

    def menu(self, pos):
        from . import menus as M
        m = M.Menu(A.Context(self.shell, self.shell.focused_panel()), "tool_strip", TX.tr("Tool strip"), help="task/layouts-and-keys", parent=self)
        m.command("shell.tool_strip", TX.tr("Open the tool strip") if self.compact else TX.tr("Close the tool strip"))
        m.command("shell.show_bins")
        m.exec(self.mapToGlobal(pos))

    def chevron_icon(self, right):
        """The chevron drawn at the tool icons' size, two strokes in the text color:
        pointing right (open it) or left (close it). As text it was a few pixels wide at
        100%."""
        size = self.iconSize().height()
        dpr = self.devicePixelRatioF()
        pm = QtGui.QPixmap(int(size * dpr), int(size * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pen = QtGui.QPen(self.shell.theme.color("text"), max(1.6, size / 10))
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        h, w = size * 0.32, size * 0.2
        for x in (size * 0.34, size * 0.6):
            a, b = (x - w / 2, x + w / 2) if right else (x + w / 2, x - w / 2)
            p.drawPolyline([QtCore.QPointF(a, size / 2 - h), QtCore.QPointF(b, size / 2), QtCore.QPointF(a, size / 2 + h)])
        p.end()
        return QtGui.QIcon(pm)

    def show_chevron(self):
        self.chevron.setText("»" if self.compact else "«")
        self.chevron.setIcon(self.chevron_icon(self.compact))
        b = self.widgetForAction(self.chevron)
        if b is not None:
            b.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.chevron.setToolTip(TX.tr("{tip}: open it", tip=self.tip("shell.tool_strip")) if self.compact else TX.tr("{tip}: close it to this", tip=self.tip("shell.tool_strip")))

    def set_compact(self, on):
        """Closed (on): the chevron alone, the strip just wide enough for it; open: every
        button. The background-work dial moves to the status bar while it is closed."""
        self.compact = bool(on)
        self.show_chevron()
        self.refresh()
        # The dial is put back where it belongs at the next status (progress.dial).
        for d in (getattr(self, "dial", None), getattr(self.shell, "_progress_dial", None)):
            if d is not None:
                d.hide()

    def kind_of(self, button):
        """The tool kind of a strip button, or ("id", panel id) for another panel's."""
        k = next((k for k, _, _ in TOOLS if self.widgetForAction(self.buttons[k]) is button), None)
        if k is None:
            k = next((("id", pid) for pid, q in self.extra.items() if self.widgetForAction(q) is button), None)
        return k

    def eventFilter(self, w, e):
        T = QtCore.QEvent.Type
        if e.type() == T.MouseButtonPress and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.pressed = (self.kind_of(w), e.position().toPoint())
        elif e.type() == T.MouseMove and self.pressed is not None and self.pressed[0] is not None:
            if (e.position().toPoint() - self.pressed[1]).manhattanLength() >= QtWidgets.QApplication.startDragDistance():
                kind = self.pressed[0]
                self.pressed = None
                w.setDown(False)
                self.drag_out(kind, w)
                return True
        elif e.type() == T.MouseButtonRelease:
            self.pressed = None
        elif e.type() == T.ContextMenu:
            # A tool's button right-clicked: that tool's menu (Close, Move to…), where it is open.
            kind = self.kind_of(w)
            h = self.host_of(kind) if kind else None
            if h is not None:
                self.shell.panel_menu(h.panel["id"], e.globalPos())
                return True
        return False

    def host_of(self, kind):
        return next((h for h in self.shell.widgets.values() if h.panel["kind"] == kind), None)

    def drag_out(self, kind, source):
        """Drag tool `kind` (or ("id", panel id)) to dock it (made first if it isn't yet,
        over the bins)."""
        if isinstance(kind, tuple):
            if kind[1] in self.shell.widgets:
                self.shell.drag(kind[1], source)
                self.refresh()
            return
        h = self.host_of(kind)
        if h is None:
            A.run(A.Context(self.shell, self.shell.focused_panel()), dict(TOOLS_ACTION)[kind])
            h = self.host_of(kind)
        if h is None:
            return
        self.shell.drag(h.panel["id"], source)
        self.refresh()

    def dragEnterEvent(self, e):
        from .shell import MIME
        if e.mimeData().hasFormat(MIME):
            pid = bytes(e.mimeData().data(MIME)).decode()
            h = self.shell.widgets.get(pid)
            if h is not None and h.panel["kind"] not in ("bins", "bin"):
                e.acceptProposedAction()
                return
        e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        """A panel dropped on the strip: among the tools again."""
        from .shell import MIME
        pid = bytes(e.mimeData().data(MIME)).decode()
        e.acceptProposedAction()
        QtCore.QTimer.singleShot(0, lambda: self.shell.move(pid, {"next_to": "bins", "zone": "center"}))

    def among_tools(self, h):
        return any(g.isAncestorOf(h) for st in self.shell.stacks() for g in st.tool_groups())

    def tip(self, action):
        a = A.ACTIONS.get(action)
        key = self.shell.key_text(action) if a is not None else ""
        return (a.title if a is not None else action) + (f" ({key})" if key else "")

    def sizeHint(self):
        """Its width, and only the height its first buttons need: it fills the window's
        height whatever it is (the tools that don't fit go in its » menu), so it mustn't
        make the window ask for room for every tool. With all of them asked for, a new
        window came up at that size, not where its layout put it (Hyprland; the UI scale
        check)."""
        full = super().sizeHint()
        return QtCore.QSize(full.width(), min(full.height(), max(self.minimumSizeHint().height(), 240)))

    def add(self, kind, name, action, fn):
        pm = I.pixmap(action, 22, self.shell.theme, self.devicePixelRatioF())
        q = QtGui.QAction(QtGui.QIcon(pm) if pm is not None else QtGui.QIcon(), name, self)
        q.setCheckable(True)
        q.triggered.connect(lambda _=False: fn())
        self.addAction(q)
        self.buttons[kind] = q
        return q

    def showing(self):
        """The kind of tool showing over the bins, or None."""
        st = self.shell.tools_showing()
        if st is None:
            return None
        for g in st.tool_groups():
            h = g.currentWidget()
            if h is not None and g.isVisible():
                return h.panel["kind"]
        return None

    def closes(self):
        """The face in use has a bin column a lit button closes (Flow, Paper)."""
        from . import shells as S
        return S.current(self.shell).bins_close

    def bins_open(self):
        return any(not st.isHidden() for st in self.shell.stacks())

    def bins_clicked(self):
        """Bins: the bin area again; lit already (the bins showing) where the face's column
        closes, the column closed."""
        if self.closes() and self.bins_open() and self.showing() is None:
            self.shell.close_bin_areas()
        else:
            self.shell.show_bins()
        self.refresh()

    def clicked(self, kind, action):
        if self.showing() == kind:
            if self.closes():
                self.shell.close_bin_areas()
            else:
                self.shell.show_bins()
        else:
            A.run(A.Context(self.shell, self.shell.focused_panel()), action)
        self.refresh()

    def others(self):
        """Panels among the tools that are none of TOOLS (Help, a script's panel): {id: title}."""
        known = {k for k, _, _ in TOOLS}
        out = {}
        for st in self.shell.stacks():
            for g in st.tool_groups():
                for i in range(g.count()):
                    p = g.widget(i).panel
                    if p["kind"] not in known:
                        out[p["id"]] = L.shown(p)
        return out

    def refresh(self):
        others = self.others()
        for pid in [k for k in self.extra if k not in others]:
            self.removeAction(self.extra.pop(pid))
        for pid, title in others.items():
            if pid not in self.extra:
                q = QtGui.QAction(title, self)
                q.setCheckable(True)
                q.triggered.connect(lambda _=False, pid=pid: self.clicked_other(pid))
                self.addAction(q)
                self.extra[pid] = q
                self.widgetForAction(q).installEventFilter(self)
        now = self.showing()
        shown = self.showing_id()
        open_ = not getattr(self, "compact", False)
        for kind, q in self.buttons.items():
            q.setChecked(kind == now if kind != "bins" else now is None and self.bins_open())
            if kind != "bins":
                # Docked elsewhere, its button goes until it is dropped back here.
                h = self.host_of(kind)
                # The Page lives beside the bins, not over them: its button stays.
                q.setVisible(open_ and (h is None or self.among_tools(h) or kind in L.BESIDE_KINDS))
            else:
                q.setVisible(open_)
        for pid, q in self.extra.items():
            q.setChecked(pid == shown)
            q.setVisible(open_)
        for q in self.actions():
            if q.isSeparator():
                q.setVisible(open_)
        if hasattr(self, "label_action"):
            self.label_action.setVisible(not open_)  # TOOLS down the closed strip

    def showing_id(self):
        st = self.shell.tools_showing()
        if st is None:
            return None
        return next((g.currentWidget().panel["id"] for g in st.tool_groups() if g.isVisible() and g.currentWidget() is not None), None)

    def clicked_other(self, pid):
        if self.showing_id() == pid:
            self.shell.show_bins()
        else:
            self.shell.show_panel(pid)
        self.refresh()
