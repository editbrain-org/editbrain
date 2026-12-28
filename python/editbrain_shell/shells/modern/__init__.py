"""Modern (docs/second-shells.md): Classic's parts arranged around the picture. The
monitors over the timeline take the window; the tools are on a rail down its left, each
opening its panel in a drawer drawn out from under the rail over whatever is beside it,
so nothing beneath moves or changes size (it opens while playing).

A drawer is joined to the rail as a drawer is to its chest: its edge stays against the
rail as it opens and closes. One is out at a time. Its outer edge is dragged to make it
wider or narrower, and it opens at that width next time (`modern.drawer_sizes`, each
tool's apart).

The drawers are the layout's too: the main window's "drawers" ({tool kind: node}), so
their panels are kept, saved and closed like any other's (layout.roots)."""

import sys

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from ... import actions as A
from ... import buttons as B
from ... import controls as C
from ... import icons as I
from ... import layout as L
from ... import theme as T
from ...actions import action
from ...tool_strip import TOOLS
from .. import Face, register

DRAWER_SIZES = "modern.drawer_sizes"  # preference: {tool kind: drawer width in points}
MENU_BAR = "modern.menu_bar"  # preference: true while the menu bar is pinned showing
RAIL_SIDE = "modern.rail_side"  # setting: "left" (the default) or "right"
FAR_SIZE = "modern.far_size"  # setting: a drawer on a second screen "own" (its width), "whole" (the screen), "last" (as last left there)
FAR_SIZES = "modern.far_sizes"  # preference: {tool kind: width on a second screen, as last left}
# On macOS the menu bar is the system's, at the top of the screen and never in the
# window: Modern leaves it there (the Menus button holds the same menus), with no pin.
SYSTEM_MENU_BAR = sys.platform == "darwin"
FAR_CHOICES = [("own", TX.tr_later("Its own width")), ("whole", TX.tr_later("The whole screen")), ("last", TX.tr_later("As wide as it was last there"))]
WIDTH = 420  # a drawer's width until it is given one
SLIDE_MS = 160
EDGE = 6  # the outer edge's grip, in points

# (panel kind, the action that shows it, its name on the rail): the bins and Find (one
# search over the footage, kinds/find.py) first, then every tool the tool strip has.
RAIL = [("bins", "window.bins", TX.tr_later("Bins")), ("find", "window.find", TX.tr_later("Find"))] + list(TOOLS)


def default_layout():
    monitors = L.split("h", [L.tabs(L.panel("source", "monitor", TX.tr_later("Source"), monitor="source")),
                             L.tabs(L.panel("record", "monitor", TX.tr_later("Record"), monitor="record"))], [1000, 1000])
    top = L.split("v", [monitors, L.tabs(L.monitor_buttons())], [1000, 44])
    root = L.split("v", [top, L.tabs(L.panel("timeline", "timeline", TX.tr_later("Timeline")))], [1100, 944])
    bars = B.default_toolbars()
    bars["top"]["labels"] = "names"  # seated in a row, each button named
    # The editing buttons seated in the timeline's own tool row, ahead of the side
    # toolbar's (which lies there): beside what they act on, never floating, and no band
    # of their own between the monitors and the timeline.
    slots = edit_slots() + [B.DIVIDER] + list(bars["side"]["slots"])
    bars["side"] = {**bars["side"], "slots": slots, "down": len(slots)}
    return {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0,
                         "pages": [{"title": TX.tr_later("Edit"), "root": root}], "toolbars": bars,
                         "drawers": {"bins": L.tabs(L.panel("bins", "bins", TX.tr_later("Bins")))}}]}


def edit_slots():
    """The editing buttons (the board's): splice in and overwrite, then lift, extract,
    add edit and a quick transition."""
    return ["editbrain.splice_in", "editbrain.overwrite", B.DIVIDER, "editbrain.lift", "editbrain.extract",
            "editbrain.add_edit", "transition.quick"]


class TopRow(QtWidgets.QToolBar):
    """Across the top: the project, the command palette's field, and in the top right
    corner the Menus button. Clicked, the menus lie along the top edge in the field's
    place, working as the menu bar does, and go again once one of their commands is
    chosen (or Menus is clicked again); Pin beside it keeps them there. The row stays the
    height it is, so nothing beneath changes size (while playing too)."""

    def __init__(self, shell, window):
        super().__init__("Modern")  # not text: the toolbar's own name
        self.setObjectName("modern_top")  # Qt keeps toolbars' places by name
        self.shell, self.window_ = shell, window
        self.setMovable(False)
        self.setFloatable(False)
        ctx = C.ShellCtx(shell)
        t = shell.theme
        m = int(t.size("space_3"))
        self.setContentsMargins(m, m // 2, m, m // 2)
        name = QtWidgets.QLabel("editbrain")
        C.heading(name, t)
        self.addWidget(name)
        self.crumb = QtWidgets.QLabel()
        C.dim(self.crumb)
        self.crumb.setContentsMargins(m, 0, 0, 0)
        self.a_crumb = self.addWidget(self.crumb)
        self.a_spring1 = self.addWidget(_spring())
        self.find = C.Button(ctx, "Find a command, a clip, a word", kind="ghost", command="shell.palette")
        self.find.setMinimumWidth(int(t.size("control_h")) * 16)
        self.a_find = self.addWidget(self.find)
        self.a_spring2 = self.addWidget(_spring())
        # The menus along the top edge: the window's own menus, in a bar of this row's.
        self.bar = QtWidgets.QMenuBar()
        self.bar.setNativeMenuBar(False)
        self.bar.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        # Each by its action: a menu added as a menu becomes this bar's in Python, and is
        # lost to the window's own bar (still its owner) when this row goes.
        for q in window.menuBar().actions():
            if q.menu() is not None:
                self.bar.addAction(q)
        self.bar.triggered.connect(self.chosen)
        self.a_bar = self.addWidget(self.bar)
        self.pin = C.Button(ctx, TX.tr("Pin"), kind="ghost", on_click=self.toggle_pin, key=False)
        self.pin.setToolTip(TX.tr("Keep the menus along the top"))
        self.a_pin = self.addWidget(self.pin)
        self.menus = C.Button(ctx, TX.tr("Menus"), on_click=self.toggle, key=False)
        self.menus.setToolTip(TX.tr("The menus, along the top"))
        self.addWidget(self.menus)
        window.windowTitleChanged.connect(self.titled)
        self.titled(window.windowTitle())
        self.pinned = bool(shell.engine.preferences(MENU_BAR).get(MENU_BAR))
        self.show_menus(self.pinned)

    def titled(self, title):
        project = title.rsplit(" — ", 1)[0] if " — " in title else ""
        self.crumb.setText(project)

    def showing(self):
        return self.a_bar.isVisible()

    def show_menus(self, on):
        """The menus along the top (on), or the project and Find again."""
        for a in (self.a_crumb, self.a_spring1, self.a_find, self.a_spring2):
            a.setVisible(not on)
        self.a_bar.setVisible(on)
        self.a_pin.setVisible(on)
        self.pin.setText(TX.tr("Unpin") if self.pinned else TX.tr("Pin"))
        self.pin.setToolTip(TX.tr("Let the menus go after a command, as before") if self.pinned else TX.tr("Keep the menus along the top"))

    def toggle(self):
        if self.showing() and not self.pinned:
            self.show_menus(False)
        else:
            self.show_menus(True)

    def chosen(self, _action):
        """A command chosen from the menus: they go, unless pinned."""
        if not self.pinned:
            self.show_menus(False)

    def toggle_pin(self):
        A.run(A.Context(self.shell, self.shell.focused_panel()), {"action": "modern.pin_menu_bar", "args": {"on": not self.pinned}})

    def set_pinned(self, on):
        self.pinned = bool(on)
        self.show_menus(self.pinned or self.showing())


def _spring():
    w = QtWidgets.QWidget()
    w.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
    return w


class Tiles(QtCore.QObject):
    """Every panel group of the main window a tile with round corners (radius_l), the
    window's color between them: rounding what each group shows, its monitors' pictures
    included (they are clipped by the group's mask)."""

    def __init__(self, shell, window):
        super().__init__(window)
        self.shell, self.window_ = shell, window
        self.seen = set()

    def dress(self):
        from ...shell import Group, Splitter
        gap = self.shell.theme.color("divider")
        for sp in self.window_.findChildren(Splitter):
            if not sp.autoFillBackground():
                pal = sp.palette()
                pal.setColor(QtGui.QPalette.ColorRole.Window, gap)
                sp.setPalette(pal)
                sp.setAutoFillBackground(True)
        for g in self.window_.findChildren(Group):
            if id(g) not in self.seen:
                self.seen.add(id(g))
                g.installEventFilter(self)
                g.destroyed.connect(lambda _=None, k=id(g): self.seen.discard(k))
            self.round(g)

    def round(self, g):
        r = float(self.shell.theme.size("radius_l"))
        path = QtGui.QPainterPath()
        h = g.currentWidget()
        if h is not None and getattr(h, "panel", {}).get("id") == "monitor_buttons" and h.childrenRect().width() > 0:
            # The transport and marks as a capsule round their buttons, under the monitors.
            box = QtCore.QRectF(h.childrenRect().translated(h.mapTo(g, QtCore.QPoint(0, 0))))
            m = float(self.shell.theme.size("space_3"))
            box = box.adjusted(-2 * m, 0, 2 * m, 0).intersected(QtCore.QRectF(g.rect()))
            path.addRoundedRect(box, box.height() / 2, box.height() / 2)
            g.setMask(QtGui.QRegion(path.toFillPolygon().toPolygon()))
            return
        path.addRoundedRect(QtCore.QRectF(g.rect()), r, r)
        g.setMask(QtGui.QRegion(path.toFillPolygon().toPolygon()))

    def undress(self):
        from ...shell import Group, Splitter
        for sp in self.window_.findChildren(Splitter):
            sp.setAutoFillBackground(False)
            sp.setPalette(QtGui.QPalette())
        for g in self.window_.findChildren(Group):
            g.removeEventFilter(self)
            g.clearMask()
        self.seen.clear()

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.Resize:
            self.round(obj)
        return False


class OpenMonitors(QtCore.QObject):
    """The monitors without their panel frames: no tab over them, each one's name on its
    picture (a small window of its own above it: the engine draws the picture into the
    monitor's), and its view controls (the header: guides, Org, Auto, Prx, the sizes, ⋯)
    in a quiet row under the picture."""

    def __init__(self, shell, window):
        super().__init__(window)
        self.shell, self.window_ = shell, window
        self.done = {}  # monitor group: (its host, the row made, the name label)
        self.timer = QtCore.QTimer(self, interval=500)
        self.timer.timeout.connect(self.follow)
        self.timer.start()

    def dress(self):
        from ...shell import Group
        live = set()
        for g in self.window_.findChildren(Group):
            h = g.currentWidget()
            if g.count() != 1 or h is None or getattr(h, "panel", {}).get("kind") != "monitor":
                continue
            live.add(g)
            if g in self.done:
                continue
            import shiboken6
            for old in (getattr(h, "modern_row", None), getattr(h, "modern_name", None)):
                if old is not None and shiboken6.isValid(old):  # from the group before a layout was applied
                    old.hide()
                    old.setParent(None)
                    old.deleteLater()
            g.tabBar().hide()
            corner = g.corner
            row = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(row)
            m = int(self.shell.theme.size("space_2"))
            lay.setContentsMargins(m, 0, m, m)
            lay.addStretch(1)
            lay.addWidget(corner)
            corner.show()
            C.dim(row)
            h.layout().addWidget(row)
            name = QtWidgets.QLabel(h)
            name.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
            name.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            t = self.shell.theme
            # A window of its own over the engine's picture, so nothing shows through it: a
            # see-through fill showed whatever its window last held (a tab's name, half a
            # line of its own), and so did the corners outside a rounded fill. Filled
            # solid, and cut to its round shape (shape_name).
            name.setAutoFillBackground(True)
            name.setStyleSheet(f"background: {t.color('sunken').name()}; color: {t.color('text').name()}; "
                               f"padding: {int(t.size('space_1'))}px {int(t.size('space_3'))}px")
            name.setFont(self.shell.panel_font("monitor", "small"))
            h.modern_row, h.modern_name = row, name
            self.done[g] = (h, row, name)
        for g in [g for g in self.done if g not in live]:
            self.undress_one(g, gone=True)
        self.follow()

    def follow(self):
        """Each name as its tab says it ("Record · Cut 4"), at its picture's top left."""
        import shiboken6
        m = int(self.shell.theme.size("space_3"))
        for g, (h, row, name) in list(self.done.items()):
            if not shiboken6.isValid(g) or not shiboken6.isValid(name):
                self.done.pop(g, None)
                continue
            text = g.tabText(g.indexOf(h)) if g.indexOf(h) >= 0 else h.panel.get("title", "")
            if name.text() != text or name.size() != name.sizeHint():
                name.setText(text)
                name.adjustSize()
                self.shape_name(name)
            name.move(m, m)
            name.setVisible(h.isVisible())
            name.raise_()

    def shape_name(self, name):
        """A name's window cut to a pill: its corners are not its own to draw."""
        r = float(self.shell.theme.size("radius_m"))
        path = QtGui.QPainterPath()
        path.addRoundedRect(QtCore.QRectF(name.rect()), r, r)
        name.setMask(QtGui.QRegion(path.toFillPolygon().toPolygon()))

    def undress_one(self, g, gone=False):
        import shiboken6
        h, row, name = self.done.pop(g)
        if shiboken6.isValid(name):
            name.hide()
            name.deleteLater()
        if not gone and shiboken6.isValid(g):
            g.setCornerWidget(g.corner, QtCore.Qt.Corner.TopRightCorner)
            g.corner.show()
            g.tabBar().show()
        if shiboken6.isValid(row):
            row.setParent(None)
            row.deleteLater()

    def undress(self):
        self.timer.stop()
        for g in list(self.done):
            self.undress_one(g)


class Edge(QtWidgets.QWidget):
    """The drawer's outer edge: dragged, the drawer wider or narrower."""

    def __init__(self, drawer):
        super().__init__(drawer)
        self.drawer = drawer
        self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
        self.setToolTip(TX.tr("Drag to make the drawer wider or narrower"))
        self.from_x = None

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), self.drawer.shell.theme.color("divider"))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.from_x = (e.globalPosition().x(), self.drawer.current_width())

    def mouseMoveEvent(self, e):
        if self.from_x is not None:
            x0, w0 = self.from_x
            dx = e.globalPosition().x() - x0
            self.drawer.set_width(w0 + (-dx if self.drawer.grows_left else dx))

    def mouseReleaseEvent(self, e):
        if self.from_x is not None:
            self.from_x = None
            self.drawer.keep_width()


class Holder(QtWidgets.QWidget):
    """A drawer's window on a second screen: frameless, it holds the drawer and nothing
    else, filling it as it is sized."""

    def __init__(self, drawer):
        # A tool window: no taskbar button of its own on Windows, and on macOS it floats
        # with the app.
        super().__init__(None, QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.FramelessWindowHint)
        self.drawer = drawer

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.drawer.held(e.size())


class Drawer(QtWidgets.QWidget):
    """One tool's drawer: a window of its own over the main window's others (the
    monitors' pictures are windows the engine draws into, so only a window above them
    shows over them), opened by growing out of the rail with its contents carried on
    its outer edge."""

    def __init__(self, face, shell, window, kind):
        super().__init__(window)
        self.face, self.shell, self.window_, self.kind = face, shell, window, kind
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
        self.setAutoFillBackground(True)
        self.body = QtWidgets.QWidget(self)
        self.body.setAutoFillBackground(True)
        self.box = QtWidgets.QVBoxLayout(self.body)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(0)
        head = QtWidgets.QHBoxLayout()
        m = int(shell.theme.size("space_2"))
        head.setContentsMargins(m, m, m, 0)
        head.addStretch(1)
        self.pin = C.Button(C.ShellCtx(shell), TX.tr("Pin"), kind="ghost", key=False,
                            on_click=lambda: A.run(A.Context(shell, shell.focused_panel()), {"action": "modern.pin", "args": {"tool": kind}}))
        self.pin.setToolTip(TX.tr("Dock it where it is (beside the rail, or on the second screen), to stay while other drawers come and go"))
        head.addWidget(self.pin)
        self.box.addLayout(head)
        self.edge = Edge(self)
        self.side = "rail"  # what it is drawn out from: the rail, or the tabs down the other edge
        self.hypr = None  # on a second screen under Hyprland: its window's address there
        self.hypr_first, self.hypr_at, self.hypr_screen = False, 0.0, None
        self.holder = None  # on a second screen: the window holding it there
        self.far_how, self.far_width = "own", None
        self.far = None  # the second screen it is on (a window of its own there), or None
        self.grows_left = False
        sizes = shell.engine.preferences(DRAWER_SIZES).get(DRAWER_SIZES) or {}
        self.width_ = int(sizes.get(kind) or WIDTH)
        self.out = 0.0  # how far out: 0 shut, 1 open
        self.anim = QtCore.QVariantAnimation(self, duration=SLIDE_MS, easingCurve=QtCore.QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self._slid)
        self.anim.finished.connect(self._ended)
        self.winId()
        self.hide()

    @property
    def content(self):
        """What the drawer holds now, under its head row: read from the drawer, not kept,
        so a panel split in place (a bin opened beside the Bins tree) is what is saved and
        revealed."""
        item = self.box.itemAt(1)
        return item.widget() if item is not None else None

    def set_content(self, w):
        if self.content is not None:
            old = self.content
            self.box.removeWidget(old)
            old.setParent(None)
            old.deleteLater()
        self.box.addWidget(w)

    def bar(self):
        return self.face.rail if self.side == "rail" else self.face.tabs

    def current_width(self):
        """Its width where it is: on a second screen as the choice there says."""
        if self.far is None:
            return self.width_
        if self.far_how == "whole":
            return self.far.geometry().width() - EDGE
        if self.far_how == "last":
            return int(self.far_width or self.width_)
        return self.width_

    def read_far(self):
        """The second screen's width choice and this tool's width there, read once as the
        drawer goes there (not at every placing: the engine is not asked as it resizes)."""
        try:
            prefs = self.shell.engine.preferences("modern.")
        except Exception:  # noqa: BLE001  (no engine: as it was)
            return
        self.far_how = prefs.get(FAR_SIZE) or "own"
        self.far_width = (prefs.get(FAR_SIZES) or {}).get(self.kind)

    def place(self):
        """Against what it is drawn out from, `out` of its width showing: the rail or the
        tabs, as tall as they are; or, on a second screen, the edge that screen shares
        with the main window's, as tall as that screen."""
        bar = self.bar()
        if bar is None:
            return
        w = self.current_width()
        if self.far is not None:
            g = self.far.geometry()
            top, h = g.y(), g.height()
            self.grows_left = self.face.far_side == "left"  # the screen is to the left: out from its right edge
            anchor = g.x() + g.width() if self.grows_left else g.x()
        else:
            at = bar.mapTo(self.window_, QtCore.QPoint(0, 0))
            top, h = at.y(), bar.height()
            anchor, self.grows_left = self.face.inner_edge(self.window_)
        shown = max(1, round((w + EDGE) * self.out))
        if self.hypr is not None:  # Hyprland places it: asked to, its contents laid out as it is sized
            self.hypr_step(shown)
            return
        self.win().setGeometry(anchor - shown if self.grows_left else anchor, top, shown, h)
        if self.holder is not None:
            self.setGeometry(0, 0, shown, h)
        self.lay_inside(shown, h)

    def lay_inside(self, shown, h):
        """The contents ride on the outer edge: drawn out, not unrolled."""
        w = self.current_width()
        if self.grows_left:
            self.body.setGeometry(EDGE, 0, w, h)
            self.edge.setGeometry(0, 0, EDGE, h)
        else:
            self.body.setGeometry(shown - EDGE - w, 0, w, h)
            self.edge.setGeometry(shown - EDGE, 0, EDGE, h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.hypr is not None:
            self.lay_inside(self.width(), self.height())

    def held(self, size):
        """Its holder sized (by Hyprland): it fills it."""
        if self.hypr is not None:
            self.setGeometry(0, 0, size.width(), size.height())

    def hypr_step(self, shown, final=False):
        """Under Hyprland, on a second screen: its width `shown` (X pixels) against the
        screens' meeting edge, as tall as the screen less Hyprland's bars, asked of
        Hyprland (it puts X11 windows where it will; a screen to the left of another has
        no X11 place to ask for). At most one step a refresh, and the last always."""
        import subprocess
        import time
        now = time.perf_counter()
        if not final and self.out not in (0.0, 1.0) and now - self.hypr_at < 0.014:
            return
        self.hypr_at = now
        m = self.hypr_screen
        sc = m.get("scale") or 1
        res = m.get("reserved") or [0, 0, 0, 0]
        mx, my, mw, mh = m["x"], m["y"], m["width"] / sc, m["height"] / sc
        top, h = my + res[1], mh - res[1] - res[3]
        wl = max(1, round(shown / sc))
        x = mx + mw - res[2] - wl if self.grows_left else mx + res[0]
        a = f'window = "address:{self.hypr}"'
        lua = ""
        if self.hypr_first:
            self.hypr_first = False
            lua += (f'hl.dispatch(hl.dsp.window.move({{ workspace = "{(m.get("activeWorkspace") or {}).get("id")}", follow = false, {a} }})) '
                    f'hl.dispatch(hl.dsp.window.float({{ action = "on", {a} }})) ')
        lua += (f'hl.dispatch(hl.dsp.window.resize({{ x = {wl}, y = {round(h)}, {a} }})) '
                f'hl.dispatch(hl.dsp.window.move({{ x = {round(x)}, y = {round(top)}, {a} }}))')
        try:
            subprocess.run(["hyprctl", "repl", lua], capture_output=True, timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def win(self):
        """The window it shows in: itself in the main window, its holder on a second screen."""
        return self.holder if self.holder is not None else self

    def go(self, screen):
        """In the main window (None), or in a window of its own on `screen` (a fresh one
        holding it: a native child made a window itself is never mapped by X11's Qt)."""
        if screen is self.far:
            if screen is not None:
                self.read_far()
            return
        self.shut()
        self.far = screen
        if screen is not None:
            self.read_far()
        self.hypr = None
        old = self.holder
        if screen is None:
            self.holder = None
            self.setParent(self.window_)
        else:
            self.holder = Holder(self)
            self.holder.setWindowTitle(f"editbrain: {self.kind}")
            self.setParent(self.holder)
            self.show()
        if old is not None:
            old.deleteLater()

    def slide(self, out):
        """Out (True) or back in, from where it is. Out from the rail with a screen beside
        it, onto that screen."""
        if out and not self.win().isVisible():
            self.go(self.face.far_screen(self.shell) if self.side == "rail" else None)
        if out and not self.win().isVisible() and self.far is not None:
            from ... import hyprland as H
            if H.here():
                # Hyprland places windows itself: found once it has the window, then put on
                # that screen and slid through it.
                self.out = 0.0
                self.holder.resize(64, 64)  # Hyprland takes no window of 1 pixel
                # Found by a title of its own, not by our process: Hyprland can give a
                # new X11 window the pid of a program gone before (seen one time in two).
                title = f"editbrain-drawer-{id(self):x}"
                self.holder.setWindowTitle(title)
                self.holder.show()
                left = [60]

                def find():
                    left[0] -= 1
                    if self.holder is None or not self.holder.isVisible():
                        return  # put away meanwhile
                    c = next((c for c in (H._json("clients") or []) if c.get("title") == title), None)
                    mon = next((m for m in (H._json("monitors") or []) if m.get("name") == self.far.name()), None) if c else None
                    if c is not None and mon is not None:
                        self.holder.setWindowTitle(f"editbrain: {self.kind}")
                        self.hypr, self.hypr_first, self.hypr_screen = c["address"], True, mon
                        self.hypr_step(1, final=True)
                        self._run(True)
                    elif left[0] > 0:
                        QtCore.QTimer.singleShot(50, find)
                    else:
                        # Never taken: out in the main window instead, rather than nowhere.
                        self.shell.say(TX.tr("The {kind} drawer couldn't go onto {screen}; it is out here instead", kind=self.kind, screen=self.far.name()))
                        self.go(None)
                        self.place()
                        self.win().show()
                        self.win().raise_()
                        self._run(True)
                self.anim.setEndValue(1.0)  # out from now, as far as the rail says
                find()
                return
        if out:
            self.place()
            self.win().show()
            self.win().raise_()
        self._run(out)

    def _run(self, out):
        self.anim.stop()
        self.anim.setStartValue(self.out)
        self.anim.setEndValue(1.0 if out else 0.0)
        self.anim.setDuration(max(1, round(SLIDE_MS * abs((1.0 if out else 0.0) - self.out))))
        self.anim.start()

    def shut(self):
        """In at once, no slide."""
        self.anim.stop()
        self.out = 0.0
        self.win().hide()

    def is_out(self):
        return self.win().isVisible() and self.anim.endValue() != 0.0

    def _slid(self, v):
        self.out = float(v)
        self.place()

    def _ended(self):
        if self.hypr is not None:
            self.hypr_step(max(1, round((self.current_width() + EDGE) * self.out)), final=True)
        if self.out <= 0.0:
            self.win().hide()
            self.hypr = None  # found again when next shown: Hyprland may give it a new place
        self.face.refresh()

    def set_width(self, w):
        if self.far is not None:
            how = self.far_how
            if how == "whole":
                return
            w = int(max(160, min(w, self.far.geometry().width() - EDGE)))
            if how == "last":
                self.far_width = w
                sizes = self.shell.engine.preferences(FAR_SIZES).get(FAR_SIZES) or {}
                sizes[self.kind] = w
                self.shell.engine.set_preference(FAR_SIZES, sizes)
                self.place()
                return
        avail = self.window_.width() - (self.face.rail.width() if self.face.rail else 0) - 40
        self.width_ = int(max(160, min(w, avail if self.far is None else w)))
        self.place()

    def keep_width(self):
        sizes = self.shell.engine.preferences(DRAWER_SIZES).get(DRAWER_SIZES) or {}
        sizes[self.kind] = self.width_
        self.shell.engine.set_preference(DRAWER_SIZES, sizes)


class Rail(QtWidgets.QToolBar):
    """Down the main window's left, in the tool strip's place: a button for each tool,
    lit while its drawer is out."""

    def __init__(self, face, shell, window):
        super().__init__("Rail")  # not text: the toolbar's own name
        self.face, self.shell = face, shell
        self.setOrientation(QtCore.Qt.Orientation.Vertical)
        self.setMovable(False)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QtCore.QSize(22, 22))
        font = self.font()
        font.setPointSizeF(font.pointSizeF() * 0.8)
        self.setFont(font)
        self.buttons = {}
        for kind, action, name in RAIL:
            name = TX.tr(name)
            icon_of = "shell.show_bins" if kind == "bins" else action
            pm = I.pixmap(icon_of, 22, shell.theme, self.devicePixelRatioF())
            q = QtGui.QAction(QtGui.QIcon(pm) if pm is not None else QtGui.QIcon(), name, self)
            q.setCheckable(True)
            a = A.ACTIONS.get(action)
            key = shell.key_text(action) if a is not None else ""
            q.setToolTip((a.title if a is not None else name) + (f" ({key})" if key else ""))
            q.triggered.connect(lambda _=False, k=kind, ac=action: self.clicked(k, ac))
            self.addAction(q)
            self.buttons[kind] = q
            b = self.widgetForAction(q)
            b.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, k=kind, b=b: self.face.tool_menu(self.shell, k, b.mapToGlobal(pos)))
        # Every button as wide as the widest, so a lit one is the same shape whichever it is.
        made = [self.widgetForAction(q) for q in self.buttons.values()]
        wide = max(b.sizeHint().width() for b in made)
        for b in made:
            b.setMinimumWidth(wide)

    side = "rail"

    def clicked(self, kind, action):
        self.face.pull(self.shell, kind, action, self.side)

    def refresh(self):
        for kind, q in self.buttons.items():
            d = self.face.drawers.get(kind)
            q.setChecked(d is not None and d.is_out() and d.side == self.side)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        for d in self.face.drawers.values():
            if d.isVisible():
                d.place()


# The right edge's tabs: (panel kind, its action, the tab's name).
EDGE_TABS = [("inspector", "inspector.window", TX.tr_later("Inspector")), ("colour", "colour.window", TX.tr_later("Color")), ("mixer", "audio.mixer", TX.tr_later("Audio"))]


class VTab(QtWidgets.QToolButton):
    """A tab down the bar beside the rail, its name written top to bottom."""

    def sizeHint(self):
        fm = self.fontMetrics()
        m = int(self.shell_.theme.size("space_3"))
        return QtCore.QSize(fm.height() + m, fm.horizontalAdvance(self.text()) + 2 * m)

    def paintEvent(self, _e):
        t = self.shell_.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        if self.isChecked() or self.underMouse():
            r = float(t.size("radius_m"))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("highlight") if self.isChecked() else t.color("button"))
            p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1), r, r)
        p.setPen(t.color("text_bright") if self.isChecked() else t.color("text_dim"))
        w, h = self.width(), self.height()
        p.translate(w / 2, h / 2)
        p.rotate(90)
        p.drawText(QtCore.QRectF(-h / 2, -w / 2, h, w), int(QtCore.Qt.AlignmentFlag.AlignCenter), self.text())


class EdgeTabs(QtWidgets.QWidget):
    """Down the main window's right edge: Inspector, Color and Audio, each sliding its
    drawer out from this edge, joined to it as the left's are to the rail."""

    side = "tabs"

    def __init__(self, face, shell, window):
        super().__init__()
        self.face, self.shell = face, shell
        v = QtWidgets.QVBoxLayout(self)
        m = int(shell.theme.size("space_2"))
        v.setContentsMargins(m, m, m, m)
        v.setSpacing(m)
        self.buttons = {}
        for kind, action, name in EDGE_TABS:
            name = TX.tr(name)
            b = VTab()
            b.shell_ = shell
            b.setText(name)
            b.setCheckable(True)
            a = A.ACTIONS.get(action)
            key = shell.key_text(action) if a is not None else ""
            b.setToolTip((a.title if a is not None else name) + (f" ({key})" if key else ""))
            b.clicked.connect(lambda _=False, k=kind, ac=action: self.face.pull(self.shell, k, ac, self.side))
            b.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, k=kind, b=b: self.face.tool_menu(self.shell, k, b.mapToGlobal(pos)))
            v.addWidget(b)
            self.buttons[kind] = b
        v.addStretch(1)

    def refresh(self):
        for kind, b in self.buttons.items():
            d = self.face.drawers.get(kind)
            b.setChecked(d is not None and d.is_out() and d.side == self.side)


# Its look (the board's): theme.FACE_LOOKS["modern"], laid over the theme chosen in Settings.
LOOK = T.FACE_LOOKS["modern"]


@register
class Modern(Face):
    name, title = "modern", TX.tr_later("Modern")
    theme = LOOK

    def __init__(self):
        self.rail = self.tabs = None
        self.drawers = {}  # tool kind: Drawer
        self.next_side = None  # the edge the drawer about to open comes from (the button's)
        self.far_side = None  # which side of the main screen the second screen is on

    def default(self, shell):
        return default_layout()

    def install(self, shell, window):
        strip = getattr(window, "tool_strip", None)
        if strip is not None:
            strip.hide()
        window.classic_strip, window.tool_strip = strip, None
        self.rail = Rail(self, shell, window)
        self.tabs = EdgeTabs(self, shell, window)
        self.seat(shell, window)
        self.top = TopRow(shell, window)
        first = next(iter(getattr(window, "toolbars", {}).values()), None)
        if first is not None:
            window.insertToolBar(first, self.top)
            window.insertToolBarBreak(first)
        else:
            window.addToolBar(QtCore.Qt.ToolBarArea.TopToolBarArea, self.top)
        if not SYSTEM_MENU_BAR:
            window.menuBar().setVisible(False)  # its menus are the top row's (Menus)
        self.tiles = Tiles(shell, window)
        self.open_monitors = OpenMonitors(shell, window)
        m = int(shell.theme.size("divider"))
        window.across.setContentsMargins(0, 0, m, m)

    def remove(self, shell, window):
        window.menuBar().setVisible(True)
        window.across.setContentsMargins(0, 0, 0, 0)
        if getattr(self, "tiles", None) is not None:
            self.tiles.undress()
            self.tiles.deleteLater()
            self.tiles = None
        if getattr(self, "open_monitors", None) is not None:
            self.open_monitors.undress()
            self.open_monitors.deleteLater()
            self.open_monitors = None
        if getattr(self, "top", None) is not None:
            window.removeToolBarBreak(next(iter(getattr(window, "toolbars", {}).values()), self.top))
            window.removeToolBar(self.top)
            self.top.deleteLater()
            self.top = None
        for d in self.drawers.values():
            d.shut()
            d.setParent(None)
            d.deleteLater()
        self.drawers = {}
        for bar in (self.rail, self.tabs):
            if bar is not None:
                bar.setParent(None)
                bar.deleteLater()
        self.rail = self.tabs = None
        window.tool_strip = getattr(window, "classic_strip", None)
        if window.tool_strip is not None:
            window.tool_strip.show()

    def built(self, shell, layout):
        nodes = (layout["windows"][0].get("drawers") or {}) if layout.get("windows") else {}
        for kind in [k for k in self.drawers if k not in nodes]:
            d = self.drawers.pop(kind)
            d.shut()
            d.setParent(None)
            d.deleteLater()
        for kind, node in nodes.items():
            d = self.drawer(shell, kind)
            d.set_content(shell.build(node))
        self.refresh()
        if getattr(self, "tiles", None) is not None:
            self.tiles.dress()
        if getattr(self, "open_monitors", None) is not None:
            self.open_monitors.dress()

    def seat(self, shell, window):
        """The rail on its side (the setting), against the window's edge, and the tabs
        beside it, nearer the picture."""
        for bar in (self.rail, self.tabs):
            window.across.removeWidget(bar)
        if self.rail_right(shell):
            window.across.addWidget(self.tabs)
            window.across.addWidget(self.rail)
        else:
            window.across.insertWidget(0, self.rail)
            window.across.insertWidget(1, self.tabs)
        for d in self.drawers.values():
            d.shut()

    def rail_right(self, shell):
        return (shell.engine.preferences(RAIL_SIDE).get(RAIL_SIDE) or "left") == "right"

    def inner_edge(self, window):
        """Where a drawer in the main window is drawn out from: the inner edge of the rail
        and the tabs beside it (so a drawer never covers either), and whether it is drawn
        out leftwards (the bars on the right)."""
        bars = [b for b in (self.rail, self.tabs) if b is not None and b.isVisible()] or [b for b in (self.rail, self.tabs) if b is not None]
        xs = [(b.mapTo(window, QtCore.QPoint(0, 0)).x(), b.width()) for b in bars]
        left = min(x for x, _ in xs) > window.width() / 2
        return (min(x for x, _ in xs), True) if left else (max(x + w for x, w in xs), False)

    def far_screen(self, shell):
        """The screen beside the main window's on the rail's side, sharing that edge, if the
        main window reaches it: there the rail's drawers come out (far_side says which side
        of the main screen it is on). Under Hyprland the screens' places are Hyprland's:
        on XWayland, X11 puts a screen left of another to its right (no X11 place is
        below 0), and a drawer came out at the far screen's far edge."""
        win = shell.windows[0]
        here = win.screen()
        if here is None or self.rail is None:
            return None
        g, w = here.geometry(), win.frameGeometry()
        right = self.rail.mapTo(win, QtCore.QPoint(0, 0)).x() > win.width() / 2
        slack = 48  # a window manager's gap round a maximized window (Hyprland: 12 here)
        if right and abs(w.right() - g.right()) > slack or not right and abs(w.left() - g.left()) > slack:
            return None
        by_name = {q.name(): q for q in QtGui.QGuiApplication.screens()}
        from ... import hyprland as H
        mons = H._json("monitors") if H.here() else None
        if mons:
            me = next((m for m in mons if m.get("name") == here.name()), None)
            if me is None:
                return None

            def box(m):
                sc = m.get("scale") or 1
                return m["x"], m["y"], m["x"] + m["width"] / sc, m["y"] + m["height"] / sc
            found = beside({m["name"]: box(m) for m in mons if m.get("name") in by_name}, here.name(), right)
            if found is not None:
                self.far_side = "right" if right else "left"
                return by_name[found]
            return None
        boxes = {n: (q.geometry().x(), q.geometry().y(), q.geometry().x() + q.geometry().width(), q.geometry().y() + q.geometry().height())
                 for n, q in by_name.items()}
        found = beside(boxes, here.name(), right)
        if found is not None:
            self.far_side = "right" if right else "left"
            return by_name[found]
        return None

    def refresh(self):
        for bar in (self.rail, self.tabs):
            if bar is not None:
                bar.refresh()

    def pull(self, shell, kind, action, side):
        """A tool's button on an edge: its drawer back in if it is out on that edge, else
        out from there (its action run, so a tool not open yet opens in it)."""
        d = self.drawers.get(kind)
        if d is not None and d.is_out() and d.side == side:
            d.slide(False)
        else:
            if d is not None and d.isVisible() and d.side != side:
                d.shut()
            self.next_side = side
            try:
                A.run(A.Context(shell, shell.focused_panel()), action)
            finally:
                self.next_side = None
        self.refresh()

    def tool_menu(self, shell, kind, at):
        """A rail button's or edge tab's right-click: pin its tool, or put it back."""
        from ... import menus as M
        m = M.Menu(A.Context(shell, shell.focused_panel()), "modern.tool", TX.tr("Tool"), help="task/layouts-and-keys")
        pinned = self.pinned(shell, kind)
        m.command("modern.pin", TX.tr("Pin it where it is"), why=TX.tr("pinned already") if pinned else None, tool=kind)
        m.command("modern.unpin", TX.tr("Back into its drawer"), why=None if pinned else TX.tr("in its drawer already"), tool=kind)
        m.exec(at)

    def pinned(self, shell, kind):
        """The ids of tool `kind`'s panels docked in the layout (not in a drawer)."""
        lay = shell.snapshot()
        return [t["id"] for w in lay["windows"] for pg in w["pages"] for _, g in L.groups(pg["root"])
                for t in g["tabs"] if t["kind"] == kind]

    def pin(self, shell, kind):
        """Tool `kind`'s drawer docked into the layout where it is: out on a second screen,
        a window of its own there in the drawer's place; else beside the monitors and
        timeline next to the rail, at its width."""
        d = self.drawers.get(kind)
        lay = shell.snapshot()
        w0 = lay["windows"][0]
        node = (w0.get("drawers") or {}).pop(kind, None)
        if d is None or node is None:
            raise RuntimeError(TX.tr("nothing in that drawer to pin"))
        if d.far is not None and d.win().isVisible():
            g, k = d.far.geometry(), d.far.devicePixelRatio()
            w = min(d.current_width() + EDGE, g.width())
            x = g.width() - w if d.grows_left else 0  # against the edge it came out from
            lay["windows"].append({"screen": d.far.name(), "geometry": [round(v * k) for v in (x, 0, w, g.height())],
                                   "state": "normal", "page": 0, "pages": [{"root": node}]})
        else:
            page = w0["pages"][w0["page"]]
            right = self.rail_right(shell)
            total = max(shell.windows[0].width(), d.width_ + 1)
            kids = [page["root"], node] if right else [node, page["root"]]
            sizes = [total - d.width_, d.width_] if right else [d.width_, total - d.width_]
            page["root"] = L.split("h", kids, sizes)
        d.shut()
        shell.apply(lay, wait=True)

    def unpin(self, shell, kind):
        """Tool `kind`'s panels taken out of the layout and put back in its drawer."""
        lay = shell.snapshot()
        ids = self.pinned(shell, kind)
        if not ids:
            raise RuntimeError(TX.tr("it is in its drawer already"))
        w0 = lay["windows"][0]
        drawers = w0.setdefault("drawers", {})
        for pid in ids:
            p = L.take(lay, pid)
            p.pop("home", None)
            node = drawers.get(kind)
            if node is not None and "tabs" in node:
                node["tabs"].append(p)
            else:
                drawers[kind] = L.tabs(p)
        shell.apply(lay, wait=True)

    def drawer(self, shell, kind):
        d = self.drawers.get(kind)
        if d is None:
            d = self.drawers[kind] = Drawer(self, shell, shell.windows[0], kind)
        return d

    def snapshot(self, shell, layout):
        from ...shell import snapshot as tree
        if self.drawers and layout.get("windows"):
            layout["windows"][0]["drawers"] = {k: tree(d.content) for k, d in self.drawers.items() if d.content is not None}
        return layout

    def opening(self, shell, panel):
        """A rail tool's panel opens in its drawer."""
        if panel["kind"] not in {k for k, _, _ in RAIL} or not shell.windows:
            return None
        d = self.drawer(shell, panel["kind"])
        d.set_content(shell.build(L.tabs(dict(panel, args=dict(panel.get("args", {}))))))
        shell.changed()
        h = shell.widgets.get(panel["id"])
        if h is not None:
            self.revealing(shell, h)  # out at once, however it was asked for (a key, a menu)
        return h

    def revealing(self, shell, host):
        for kind, d in self.drawers.items():
            if d.content is not None and (d.content is host or d.content.isAncestorOf(host)):
                if self.next_side is not None and self.next_side != d.side:
                    d.shut()
                    d.side = self.next_side
                for other in self.drawers.values():
                    if other is not d and other.isVisible():
                        other.shut()
                if not d.is_out():
                    d.slide(True)
                break
        self.refresh()


@action("modern.pin_menu_bar", "Pin the menus")
def pin_menu_bar(ctx, on=None):
    """In Modern: keep the menus along the top (on), or have them show from the Menus
    button and go after a command is chosen (off); none given, the other way."""
    sh = ctx.shell
    if on is None:
        on = not bool(sh.engine.preferences(MENU_BAR).get(MENU_BAR))
    sh.engine.set_preference(MENU_BAR, bool(on))
    top = getattr(face_object(), "top", None)
    if sh.face == "modern" and top is not None:
        top.set_pinned(bool(on))


def face_object():
    from .. import FACES
    return FACES["modern"]


A.NOT_IN_BAR["modern.pin_menu_bar"] = ("control", "shells/modern/__init__.py", "the Pin beside Modern's Menus button")  # not text
I.NOT_BUTTONS["modern.pin_menu_bar"] = "the Pin beside Modern's Menus button, its own"  # not text


@action("modern.pin", "Pin a tool")
def pin_tool(ctx, tool):
    """In Modern: dock a tool (Bins, the Mixer, the Inspector…) out of its drawer where it
    is: out on the second screen, a window there in the drawer's place; else beside the
    monitors and timeline, next to the rail. It stays while other drawers come and go."""
    face_object().pin(ctx.shell, tool)


@action("modern.unpin", "Put a tool back in its drawer")
def unpin_tool(ctx, tool):
    """In Modern: a pinned tool back into its drawer on the rail."""
    face_object().unpin(ctx.shell, tool)


for _n in ("modern.pin", "modern.unpin"):
    A.NOT_IN_BAR[_n] = ("args", "", "takes a tool; a rail button's right-click and a drawer's Pin are its form")  # not text
    I.NOT_BUTTONS[_n] = "takes a tool: a drawer's Pin, and a rail button's right-click"  # not text


def _place():
    from ... import menus as M
    M.PLACES["modern.tool"] = "a tool's button on Modern's rail, or its tab down the right edge"  # not text


_place()


def beside(boxes, here, right):
    """The screen sharing the edge of screen `here` on its right (else left) side, among
    `boxes` {name: (x0, y0, x1, y1)} in one coordinate space, overlapping it top to
    bottom; None if there is none. (Windows, macOS and X11 give Qt the screens' real
    places; under Hyprland they come from Hyprland.)"""
    x0, y0, x1, y1 = boxes[here]
    for name, (a0, b0, a1, b1) in boxes.items():
        if name == here or b1 <= y0 or b0 >= y1:
            continue
        if (right and abs(a0 - x1) <= 2) or (not right and abs(a1 - x0) <= 2):
            return name
    return None


def set_rail_side(ctx, side):
    """Settings: the rail's side, put in place at once in Modern."""
    ctx.engine.set_preference(RAIL_SIDE, side)
    sh = getattr(ctx, "shell", None) or getattr(ctx, "_shell", None)
    m = face_object()
    if sh is not None and getattr(sh, "face", "") == "modern" and m.rail is not None:
        m.seat(sh, sh.windows[0])
