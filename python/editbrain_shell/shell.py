"""Windows, pages, splits and tab groups, built from a layout (layout.py) and kept in the
engine's "shell.layout" preference.

Each window has page tabs across its top; the selected page fills it. A page holds
splits with dividers to drag, and tab groups of panels. A panel's tab is dragged onto a
group (as a tab, or beside it: left, right, top, bottom), onto a window's page tabs (a
page of its own) or off every window (a window of its own); its menu does the same.
Every change is saved half a second after it stops, and a layout set in the engine by
anyone else (a script) is built at once. Named layouts are in "shell.layouts".

Keys run actions (actions.py) by the keymap in "shell.keymap", named ones in
"shell.keymaps"; the actions there are, with their titles, in "shell.actions" for
scripts and keymap editors to read. Clicking a panel focuses it: its kind picks the
keymap section tried first (then the keys its kind binds itself), and a monitor (or
the timeline, for record) becomes the active one.

Panels are kinds from the registry, loaded from files and loaded again when one is
saved (panels.py). The theme (theme.py) is the "shell.theme" preference, used at once
when it or its file changes.
"""

import gc
import json
import os
import subprocess
import sys
import threading
import time

import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX

from . import actions as A
from . import trim_view as _trim_view  # its actions: Trim shows, the keypad's Enter
from . import errors as _errors
from . import busy_notice as _busy_notice
from . import starting as _starting
from . import trail as _trail
from . import bug_notes as _bug_notes
from . import bug_send as _bug_send  # noqa: F401  (its commands)
from . import waits as _waits  # noqa: F401  (its action)
from . import about as _about  # noqa: F401  (its action)
from . import updates as _updates  # noqa: F401  (its action)
from . import whats_new as _whats_new  # noqa: F401  (its action)
from . import ai_policy_ui as _ai_policy_ui
from . import particles as _particles  # noqa: F401  (its action)
from . import file_check as _file_check  # noqa: F401  (its action)
from . import buttons as _buttons
from . import controls as CT
from . import icons as _icons
from . import icon_files as _icon_files  # noqa: F401  (its actions)
from . import xhints as _xhints
from . import hyprland as _hyprland
from . import interface as _interface
from . import interface_actions as _interface_actions
from . import generating as _generating
from . import renders_cache as _renders_cache
from . import system_analytics as _system_analytics
from . import generate_ui as _generate_ui  # noqa: F401  (its actions)
from . import gen_setup as _gen_setup  # noqa: F401  (its actions)
from . import requests as _requests
from . import ai_consent as _ai_consent
from . import ai_preview as _ai_preview
from . import multicam as _multicam
from . import titler_monitor as _titler_monitor
from . import syncmode as _syncmode
from . import channels as _channels  # noqa: F401  (its actions)
from . import alpha as _alpha  # noqa: F401  (its actions)
from . import waves as _waves  # noqa: F401  (its actions)
from . import colour as _colour  # noqa: F401  (its actions)
from . import colour_lists as _colour_lists  # noqa: F401  (its actions)
from . import media_places as _media_places
from . import generated as _generated  # noqa: F401  (its actions)
from . import correction as _correction  # noqa: F401  (its actions)
from . import compare as _compare  # noqa: F401  (its actions)
from . import proxies as _proxies  # its actions
from . import inspector as _inspector  # noqa: F401  (its actions)
from . import paste_settings as _paste_settings  # noqa: F401  (its actions)
from . import layout as L
from . import levels as _levels  # noqa: F401  (its actions)
from . import markers as _markers  # noqa: F401  (its actions)
from . import menus
from . import shells as _shells  # the faces: Classic, Modern, Paper, Flow
from . import matchframe as _matchframe  # noqa: F401  (its actions)
from . import screening as _screening  # noqa: F401  (its actions)
from . import deletes as _deletes  # noqa: F401  (its actions)
from . import moves as _moves  # noqa: F401  (its actions)
from . import settings_file as _settings_file  # noqa: F401  (its actions)
from . import sharing as _sharing
from . import activity as _activity
from . import jobs as _jobs
from . import projects_window as _projects_window
from . import libraries as _libraries  # noqa: F401  (its actions)
from . import project_media as _project_media  # noqa: F401  (its action)
from . import progress as _progress
from . import help as H
from . import output as _output  # noqa: F401  (its actions)
from . import frames as _frames  # noqa: F401  (its actions)
from . import avid_convert as _avid_convert  # noqa: F401  (its actions)
from . import project_copy as _project_copy  # noqa: F401  (its actions)
from . import media_tool_open as _media_tool_open  # noqa: F401  (its action)
from . import settings as _settings
from . import titles as _titles  # noqa: F401  (its actions)
from . import transitions as _transitions  # noqa: F401  (its actions)
from . import words as _words  # noqa: F401  (its actions)
from . import editlist as _editlist  # noqa: F401  (its actions)
from . import interchange as _interchange  # noqa: F401  (its actions)
from . import pages as _pages  # noqa: F401  (its actions)
from . import drops as _drops
from . import panels as _panels
from . import faces as _faces  # its actions; the engine's progress finding faces told to the panels
from . import characters as _characters  # its search; what it found, shown while open
from . import speed_ui as _speed_ui  # noqa: F401  (its actions: Speed…, Freeze frame, Fit to fill)
from . import shots as _shots  # noqa: F401  (its actions: Clip ▸ Shot)
from . import inserts_ui as _inserts_ui  # noqa: F401  (its actions: audio inserts, buses, chain presets)
from . import captions_ui as _captions_ui  # noqa: F401  (its actions: caption tracks, cues, standards, styles, files)
from . import masking as _masking  # noqa: F401  (its actions: the mask tools on the record monitor)
from . import keying as _keying  # noqa: F401  (its actions: the Keyer and its eyedropper)
from . import painting as _painting  # noqa: F401  (its actions: the paint tools on the record monitor)
from . import surround as _surround  # noqa: F401  (its action: the speaker test)
from . import ofx as _ofx  # noqa: F401  (its actions: OpenFX effects added, removed, rendered; the scan)
from . import stabilizing as _stabilizing  # noqa: F401  (its actions: Analyze, on or off, Lock)
from . import plugins_ui as _plugins_ui  # its actions: scan, reload, replace; a plugin that stops said
from . import titler as _titler  # noqa: F401  (its actions)
from . import panels
from . import projects as P
from . import theme as T
from .palette import Palette

MIME = "application/x-editbrain-panel"
LAYOUT, LAYOUTS = "shell.layout", "shell.layouts"
MY_DEFAULT = "shell.default_layout"  # preference: the layout Default layout goes back to, if the user made one
SCALE = "shell.scale"  # preference: the interface's size, percent (100: as the desktop has it)
SCALES = (100, 125, 150, 175, 200, 250, 300)
SCALE_ENV = "EDITBRAIN_SHELL_SCALE"  # the scale __main__ started Qt at


def desktop_scale():
    """The interface's size when no preference names one: 100, as the desktop has it,
    except on XWayland (a Wayland desktop; __main__ puts Qt on X11 there, the engine
    drawing by X11 window id), which leaves scaling to the program: then the desktop's
    own, from GDK_SCALE (Omarchy, GNOME) or the focused monitor's Hyprland scale, so a
    2x screen gets a 200% interface on any machine without anyone setting it."""
    if not os.environ.get("WAYLAND_DISPLAY") or os.environ.get("QT_QPA_PLATFORM") != "xcb":
        return 100
    try:
        scale = round(float(os.environ.get("GDK_SCALE", "")) * 100)
        if 100 <= scale <= 300:
            return scale
    except ValueError:
        pass
    try:
        out = subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True, timeout=2).stdout
        for m in json.loads(out):
            if m.get("focused"):
                scale = round(float(m.get("scale", 1)) * 100)
                if 100 <= scale <= 300:
                    return scale
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 100
KEYMAP, KEYMAPS, ACTIONS = "shell.keymap", "shell.keymaps", "shell.actions"
KEYS = "shell.keys"  # the keys in use (the defaults with the keymap's changes made), for anyone reading
ROLES = {1: "record", 2: "source"}
STOP_TO_RESIZE = TX.tr_later("Stop play to resize")
TIP_MS = 2000  # the tip stays this long after the last refusal
SAVE_AFTER_MS = 500


def canonical(layout):
    return json.dumps(layout, sort_keys=True)


class Overlay(QtWidgets.QWidget):
    """Where a dragged panel will land: a tint over the place, or (solid) the bar
    showing which two tabs it goes between. A window no one frames, so it shows over
    the monitors' native windows too, and never takes the mouse."""

    def __init__(self, solid=False):
        T = QtCore.Qt.WindowType
        super().__init__(None, T.ToolTip | T.FramelessWindowHint | T.WindowStaysOnTopHint | T.X11BypassWindowManagerHint
                         | T.WindowTransparentForInput | T.WindowDoesNotAcceptFocus)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.solid = solid

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        drop = QtWidgets.QApplication.instance().property("drop_color") or QtGui.QColor(90, 170, 255)
        radius = float(QtWidgets.QApplication.instance().property("drop_radius") or 0)
        if self.solid:
            p.fillRect(self.rect(), drop)
        elif radius:  # a face's look: the place a rounded card of the drop color
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            tint = QtGui.QColor(drop)
            tint.setAlpha(70)
            edge = QtGui.QColor(drop)
            edge.setAlpha(230)
            p.setPen(QtGui.QPen(edge, 2))
            p.setBrush(tint)
            p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(3, 3, -3, -3), radius, radius)
        else:
            tint = QtGui.QColor(drop)
            tint.setAlpha(60)
            p.fillRect(self.rect(), tint)
            edge = QtGui.QColor(drop)
            edge.setAlpha(230)
            p.setPen(QtGui.QPen(edge, 2))
            p.drawRect(self.rect().adjusted(1, 1, -2, -2))

    def show_at(self, widget, rect):
        self.setGeometry(QtCore.QRect(widget.mapToGlobal(rect.topLeft()), rect.size()))
        self.show()
        self.raise_()


GUIDE = 34  # px: a drop button's side
GUIDE_GAP = 4


def compass(center):
    """The five drop buttons round `center` (a QPoint), by zone: a cross, the middle
    one in it."""
    b, g = GUIDE, GUIDE_GAP
    step = b + g
    at = lambda dx, dy: QtCore.QRect(center.x() - b // 2 + dx * step, center.y() - b // 2 + dy * step, b, b)  # noqa: E731
    return {"center": at(0, 0), "left": at(-1, 0), "right": at(1, 0), "top": at(0, -1), "bottom": at(0, 1)}


def edge_marks(rect, below=36):
    """A drop button at the middle of each edge of `rect` (a page), inside it; the top
    one `below` down, under the panels' tabs and header buttons."""
    b, m = GUIDE, 6
    cx, cy = rect.center().x() - b // 2, rect.center().y() - b // 2
    return {"left": QtCore.QRect(rect.left() + m, cy, b, b), "right": QtCore.QRect(rect.right() - m - b + 1, cy, b, b),
            "top": QtCore.QRect(cx, rect.top() + below, b, b), "bottom": QtCore.QRect(cx, rect.bottom() - m - b + 1, b, b)}


def compass_fits(size):
    return size.width() >= 3 * GUIDE + 2 * GUIDE_GAP + 40 and size.height() >= 3 * GUIDE + 2 * GUIDE_GAP + 60


class Guides(QtWidgets.QWidget):
    """While a panel is dragged, in a face whose theme asks for them (drop_guides): the
    buttons to drop it on, a cross in the middle of the panel under the pointer (its
    side, or among its tabs) and one along each edge of its page (beside the whole page),
    the one it would land by lit. A window no one frames over the page, as the Overlay
    is, so it shows over the monitors' native windows too and never takes the mouse."""

    def __init__(self, shell):
        T = QtCore.Qt.WindowType
        super().__init__(None, T.ToolTip | T.FramelessWindowHint | T.WindowStaysOnTopHint | T.X11BypassWindowManagerHint
                         | T.WindowTransparentForInput | T.WindowDoesNotAcceptFocus)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.shell = shell
        self.cross, self.edges, self.lit = {}, {}, None

    def show_for(self, group, lit):
        """Over `group`'s page: its cross (if it is big enough for one) and the page's
        edge buttons; `lit` the zone ("left"...) or ("edge", side) it would land by."""
        page = group.page_widget() or group
        origin = page.mapToGlobal(QtCore.QPoint(0, 0))
        self.setGeometry(QtCore.QRect(origin, page.size()))
        off = group.mapTo(page, QtCore.QPoint(0, 0))
        self.cross = {z: r.translated(off) for z, r in compass(group.rect().center()).items()} if compass_fits(group.size()) else {}
        self.edges = edge_marks(page.rect()) if page is not group else {}
        if lit != self.lit or not self.isVisible():
            self.lit = lit
            self.update()
        self.show()
        self.raise_()

    def paintEvent(self, _e):
        t = self.shell.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        drop = t.color("drop")
        if self.cross:
            pad = GUIDE_GAP + 2
            box = QtCore.QRectF(self.cross["left"].left() - pad, self.cross["top"].top() - pad,
                                3 * GUIDE + 2 * GUIDE_GAP + 2 * pad, 3 * GUIDE + 2 * GUIDE_GAP + 2 * pad)
            back = QtGui.QColor(t.color("bar"))
            back.setAlpha(150)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(back)
            p.drawRoundedRect(box, t.size("radius_l"), t.size("radius_l"))
        for zone, r in self.cross.items():
            self.button(p, t, drop, QtCore.QRectF(r), zone, self.lit == zone)
        for side, r in self.edges.items():
            self.button(p, t, drop, QtCore.QRectF(r), side, self.lit == ("edge", side), whole=True)

    def button(self, p, t, drop, r, zone, lit, whole=False):
        """One drop button: a small panel with the part it would fill marked (the page's
        whole edge for one along the page's edge); lit, filled with the drop color."""
        rad = float(t.size("radius_m"))
        face = QtGui.QColor(drop) if lit else QtGui.QColor(t.color("button"))
        face.setAlpha(255 if lit else 235)
        p.setPen(QtGui.QPen(t.color("button_edge") if not lit else drop, 1))
        p.setBrush(face)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        ink = t.color("text_bright") if lit else t.color("text_dim")
        inner = r.adjusted(8, 8, -8, -8)
        p.setPen(QtGui.QPen(ink, 1.2))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(inner, 2, 2)
        part = QtCore.QRectF(inner)
        half = 0.5 if not whole else 0.34
        if zone == "left":
            part.setWidth(inner.width() * half)
        elif zone == "right":
            part.setLeft(inner.right() - inner.width() * half)
        elif zone == "top":
            part.setHeight(inner.height() * half)
        elif zone == "bottom":
            part.setTop(inner.bottom() - inner.height() * half)
        fill = QtGui.QColor(ink if lit else drop)
        fill.setAlpha(230 if lit else 200)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(part.adjusted(1.5, 1.5, -1.5, -1.5), 1.5, 1.5)


def grip(new_window=False, blocked=False, size=36):
    """The cursor while a panel is dragged: a closed hand gripping a document's corner,
    in the white and black of the desktop's cursors; with a small window beside it where
    the drop makes a window of its own, or a no sign where nothing can be dropped."""
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.scale(size / 36, size / 36)
    ink = QtGui.QPen(QtGui.QColor("black"), 1.4)
    pt = lambda *xy: [QtCore.QPointF(x, y) for x, y in xy]
    p.setPen(ink)
    p.setBrush(QtGui.QColor("white"))
    p.drawPolygon(QtGui.QPolygonF(pt((12, 1.5), (27, 1.5), (33, 7.5), (33, 27), (12, 27))))
    p.drawPolyline(QtGui.QPolygonF(pt((27, 1.5), (27, 7.5), (33, 7.5))))
    p.setPen(QtGui.QPen(QtGui.QColor("#888"), 1.2))
    for y in (11, 15, 19, 23):
        p.drawLine(QtCore.QPointF(17, y), QtCore.QPointF(29, y))
    p.setPen(ink)
    p.drawRoundedRect(QtCore.QRectF(2, 17, 17, 15), 5, 5)
    for x in (4.5, 8.5, 12.5, 16.5):
        p.drawEllipse(QtCore.QPointF(x, 17.5), 2.6, 3)
    p.drawRoundedRect(QtCore.QRectF(1.5, 21, 11, 4.6), 2.3, 2.3)
    if new_window:
        p.drawRect(QtCore.QRectF(21, 22, 14, 12))
        p.setBrush(QtGui.QColor("#3a82dc"))
        p.drawRect(QtCore.QRectF(21, 22, 14, 3.5))
    if blocked:
        p.setPen(QtGui.QPen(QtGui.QColor("#d03030"), 2.4))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawEllipse(QtCore.QPointF(28, 28), 6, 6)
        p.drawLine(QtCore.QPointF(24, 32), QtCore.QPointF(32, 24))
    p.end()
    return pm


def gap(bar, x):
    """The place among a tab bar's tabs nearest x, and where its marker goes."""
    for i in range(bar.count()):
        r = bar.tabRect(i)
        if x < r.center().x():
            return i, r.left()
    return bar.count(), bar.tabRect(bar.count() - 1).right() + 1 if bar.count() else 0


def caret(bar, at_x):
    """The insertion bar's place, in the tab bar's own coordinates."""
    return QtCore.QRect(max(0, at_x - 2), 0, 4, bar.height())


BAR_KINDS = {"buttonbar", "toolband"}


def group_kinds(g):
    return {g.widget(i).panel["kind"] for i in range(g.count())}  # panels that are a bar of buttons: no tabs, and clicking one leaves the focus where it was



def _pref(sh, key, default):
    return sh.engine.preferences(key).get(key, default)


# The menu bar's entries that are one of a setting's choices, ticked when that choice is
# the one set (never shown without ticks).
CHOSEN = {
    "shell.unpatched_ask": lambda sh: _pref(sh, A.UNPATCHED, "leave_out") == "ask",
    "shell.unpatched_add": lambda sh: _pref(sh, A.UNPATCHED, "leave_out") == "add",
    "shell.unpatched_leave_out": lambda sh: _pref(sh, A.UNPATCHED, "leave_out") == "leave_out",
    "shell.match_first_ask": lambda sh: _pref(sh, A.MATCH_FIRST, "ask") == "ask",
    "shell.match_first_match": lambda sh: _pref(sh, A.MATCH_FIRST, "ask") == "match",
    "shell.match_first_keep": lambda sh: _pref(sh, A.MATCH_FIRST, "ask") == "keep",
    "trim.shows_both": lambda sh: _trim_view.shows(sh) == "both",
    "trim.shows_this": lambda sh: _trim_view.shows(sh) == "this",
    "trim.shows_off": lambda sh: _trim_view.shows(sh) == "off",
    "trim.mode": lambda sh: _trim_view.mode(sh),
    "editbrain.edits_every_track": lambda sh: _pref(sh, A.EDITS_EVERY_TRACK, False) is True,
}

class GroupBar(QtWidgets.QTabBar):
    """A group's tabs. Dragging one takes its panel along; right-click for its menu."""

    def __init__(self, group):
        super().__init__()
        self.group = group
        self.pressed = None
        self.setDrawBase(False)

    def mousePressEvent(self, e):
        self.pressed = (e.position().toPoint(), self.tabAt(e.position().toPoint()))
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.pressed and self.pressed[1] >= 0 and (e.position().toPoint() - self.pressed[0]).manhattanLength() > QtWidgets.QApplication.startDragDistance():
            panel_id = self.group.widget(self.pressed[1]).panel["id"]
            self.pressed = None
            if not self.group.shell.refused(self, e.globalPosition().toPoint()):
                self.group.shell.drag(panel_id, self)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self.pressed = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        """A tab double-clicked: that panel fills the window (the rest folded to strips), or
        it all goes back (maximize.py)."""
        i = self.tabAt(e.position().toPoint())
        if i >= 0 and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.group.shell.expand(self.group.widget(i).panel["id"])
            return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        i = self.tabAt(e.pos())
        if i >= 0:
            self.group.shell.panel_menu(self.group.widget(i).panel["id"], e.globalPos())

    def paintEvent(self, e):
        super().paintEvent(e)
        # A bin's tab carries whose it is along its top edge: green yours, red someone else's.
        hs = getattr(self.group.shell, "holds", None)
        if hs is None or not hs.held:
            return
        p = None
        for i in range(self.count()):
            w = self.group.widget(i)
            pid = getattr(w, "panel", {}).get("id", "") if w is not None else ""
            if not pid.startswith("bin-"):
                continue
            try:
                st = hs.state(int(pid[4:]))
            except ValueError:
                continue
            if st is None:
                continue
            if p is None:
                p = QtGui.QPainter(self)
            r = self.tabRect(i)
            p.fillRect(QtCore.QRect(r.left(), r.top(), r.width(), 3), self.group.shell.theme.color(st))


class Group(QtWidgets.QTabWidget):
    """A tab group: panels on top of each other, one showing. Takes dropped panels."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.tools = False  # the tools over the bin area: the tool strip is its tabs
        self.setTabBar(GroupBar(self))
        self.setDocumentMode(True)
        self.setAcceptDrops(True)
        self.currentChanged.connect(lambda _: shell.tools_changed() if self.tools else shell.changed())
        # The header (docs/design-guide.md, rule 3): right of the tabs, the showing panel's
        # own view controls, then ⋯ (its right-click menu: nothing is right-click only).
        t = shell.theme
        self.corner = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(self.corner)
        cl.setContentsMargins(0, 0, int(t.size("space_2")), 0)
        cl.setSpacing(int(t.size("space_2")))
        self.header_slot = QtWidgets.QHBoxLayout()
        self.header_slot.setContentsMargins(0, 0, 0, 0)
        self.header_slot.setSpacing(int(t.size("space_2")))
        cl.addLayout(self.header_slot)
        # Over the bins in a window with no tool strip: the way back to them.
        self.bins_button = QtWidgets.QToolButton(text=TX.tr("Bins"))
        self.bins_button.setAutoRaise(True)
        self.bins_button.setToolTip(TX.tr("Show the bins again (Esc in a tool)"))
        self.bins_button.setProperty("editbrain_help", "shell.show_bins")
        self.bins_button.clicked.connect(lambda: shell.show_bins())
        self.bins_button.hide()
        cl.addWidget(self.bins_button)
        self.fold = CT.IconButton(A.Context(shell, None), "shell.fold_panel", on_click=self.fold_me)
        self.fold.setToolTip(TX.tr("Fold these tabs to a strip (click the strip to open them again)"))
        cl.addWidget(self.fold)
        self.more = QtWidgets.QToolButton(text="⋯")
        self.more.setAutoRaise(True)
        self.more.setObjectName("panel_more")
        self.more.setFixedSize(int(t.size("icon_button")), int(t.size("icon_button")))
        self.more.setToolTip(TX.tr("This panel's menu (its right-click)"))
        self.more.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.more.clicked.connect(self.more_menu)
        cl.addWidget(self.more)
        self.corner.setFixedHeight(int(t.size("header_h")))
        self.setCornerWidget(self.corner, QtCore.Qt.Corner.TopRightCorner)
        self.showing_header = None
        self.stripped = False
        self.currentChanged.connect(lambda _: (self.only_current(), self.show_header()))

    def fold_me(self):
        h = self.currentWidget()
        if h is not None:
            A.run(A.Context(self.shell, h.panel), {"action": "shell.fold_panel", "args": {"panel": h.panel["id"], "folded": True}})

    def only_current(self):
        """Tools under the strip: the showing tool's tab alone (the strip is the others');
        elsewhere every tab."""
        cur = self.currentIndex()
        for i in range(self.count()):
            self.tabBar().setTabVisible(i, not self.stripped or i == cur)

    def show_header(self):
        """The showing panel's header in the corner (the others' kept, hidden)."""
        h = self.currentWidget()
        w = h.header() if h is not None and hasattr(h, "header") else None
        if self.showing_header is not None and self.showing_header is not w:
            try:
                self.showing_header.hide()
            except RuntimeError:
                pass
        if w is not None:
            if w.parent() is not self.corner:
                self.header_slot.addWidget(w)
            w.show()
        self.showing_header = w

    def more_menu(self):
        """⋯: the showing panel's own right-click menu, else its tab's."""
        h = self.currentWidget()
        if h is None or not hasattr(h, "panel"):
            return
        at = self.more.mapToGlobal(QtCore.QPoint(0, self.more.height()))
        inst = getattr(h, "instance", None)
        self.shell.own_menu = h.panel["id"]  # its menu ends with "This panel" (menus.Menu)
        try:
            if inst is not None and inst.more_menu(at):
                return
        except Exception as ex:  # noqa: BLE001
            self.shell.say(f"{h.panel['title']} panel's menu: {ex}")
        finally:
            self.shell.own_menu = None
        self.shell.panel_menu(h.panel["id"], at)

    def tools_tabs_changed(self):
        if self.tools:
            self.shell.tools_changed()

    def setCurrentWidget(self, w):
        """Brought forward, it shows: in a stack, the side of it it is on comes forward."""
        super().setCurrentWidget(w)
        self.shell.reveal(self)

    def tabInserted(self, i):
        super().tabInserted(i)
        self.dress(i)
        self.fit_bars()
        self.tools_tabs_changed()

    def dress(self, i):
        """Tab i's title, with what its panel shows after it and in its color when the
        panel says (ctx.show_in_tab: the monitors and the timeline); not kept in the layout."""
        h = self.widget(i)
        panel = getattr(h, "panel", None)
        if panel is None:
            return
        text, colour = getattr(h, "tab_extra", None) or ("", None)
        self.setTabText(i, f"{L.shown(panel)} · {text}" if text else L.shown(panel))
        self.tabBar().setTabTextColor(i, self.shell.theme.color(colour) if colour else QtGui.QColor())

    def tabRemoved(self, i):
        super().tabRemoved(i)
        self.fit_bars()
        self.tools_tabs_changed()

    def fit_bars(self):
        """A group holding only bars of buttons shows no tabs, and is as tall (or, a bar
        down the side, as wide) as its bar."""
        hosts = [self.widget(i) for i in range(self.count())]
        only = bool(hosts) and all(h.panel["kind"] in BAR_KINDS for h in hosts)
        # The tools' tabs are the tool strip: under it, only the showing tool's tab shows,
        # so it keeps the header every panel has (its view controls and ⋯) and its tab's
        # right-click (Close, Move to…, Maximize). The Bins panel keeps its tab: dragged,
        # the whole bin area moves (Shell.move). In a window with no tool strip the tools
        # keep their tabs, and a Bins button brings the bins back.
        stripped = self.tools and getattr(self.window(), "tool_strip", None) is not None
        self.stripped = stripped
        self.tabBar().setVisible(not only)
        self.corner.setVisible(not only)
        self.bins_button.setVisible(self.tools and not stripped)
        self.only_current()
        self.show_header()
        big = 16777215  # QWIDGETSIZE_MAX
        if not only:
            self.setMaximumSize(big, big)
            return
        hint = self.currentWidget().sizeHint()
        bar = getattr(getattr(self.currentWidget(), "instance", None), "bar", None)
        if bar is not None and bar.vertical():
            self.setMaximumSize(hint.width(), big)
        else:
            self.setMaximumSize(big, hint.height())

    def minimumSizeHint(self):
        """The room the tab showing needs, not the largest of them all: a wide panel in
        a tab behind keeps no one from making the group small."""
        bar = self.tabBar().minimumSizeHint()
        w = self.currentWidget()
        page = w.minimumSizeHint().expandedTo(w.minimumSize()) if w is not None else QtCore.QSize(0, 0)
        return QtCore.QSize(max(page.width(), min(bar.width(), 120)), bar.height() + page.height())

    def guided(self):
        return bool(self.shell.theme.size("drop_guides"))

    def zone(self, pos):
        if self.guided() and compass_fits(self.size()):
            for z, r in compass(self.rect().center()).items():
                if r.contains(pos):
                    return z
        r = self.rect()
        x, y = pos.x() / max(r.width(), 1), pos.y() / max(r.height(), 1)
        edge = min((x, "left"), (1 - x, "right"), (y, "top"), (1 - y, "bottom"))
        return edge[1] if edge[0] < 0.25 else "center"

    EDGE = 28  # px: a drop this near the window's own edge goes beside the whole page

    def page_widget(self):
        """The page this group is on (the window's page stack's child holding it)."""
        pages = getattr(self.window(), "stack", None)
        w, p = self, self.parentWidget()
        while p is not None and p is not pages:
            w, p = p, p.parentWidget()
        return w if p is not None else None

    def page_edge(self, pos):
        """The side of the page a drop at pos lands beside the whole of, or None: within
        EDGE of the window's edge, on a page holding more than this group."""
        page = self.page_widget()
        if page is None or page is self:
            return None
        q = self.mapTo(page, pos)
        r = page.rect()
        if self.guided():
            for side, m in edge_marks(r).items():
                if m.contains(q):
                    return side
            if compass_fits(self.size()) and any(c.contains(pos) for c in compass(self.rect().center()).values()):
                return None  # on the cross: its button says
        # The top band starts under the tabs, which take a drop among them.
        top = q.y() - self.tabBar().height() if self.tabBar().isVisible() else q.y()
        near = [(q.x(), "left"), (r.width() - q.x(), "right"), (top if top >= 0 else 10 ** 6, "top"), (r.height() - q.y(), "bottom")]
        d, side = min(near)
        return side if d < self.EDGE else None

    def page_rect(self, side):
        page = self.page_widget()
        r = page.rect()
        w, h = max(r.width() // 5, 120), max(r.height() // 5, 80)
        rect = {"left": QtCore.QRect(0, 0, w, r.height()), "right": QtCore.QRect(r.width() - w, 0, w, r.height()),
                "top": QtCore.QRect(0, 0, r.width(), h), "bottom": QtCore.QRect(0, r.height() - h, r.width(), h)}[side]
        return page, rect

    def zone_rect(self, zone):
        r = self.rect()
        w, h = r.width(), r.height()
        return {"left": QtCore.QRect(0, 0, w // 2, h), "right": QtCore.QRect(w - w // 2, 0, w // 2, h),
                "top": QtCore.QRect(0, 0, w, h // 2), "bottom": QtCore.QRect(0, h - h // 2, w, h // 2)}.get(zone, r)

    def paintEvent(self, e):
        # The strip behind the tabs is bar gray right across, not only under the tabs.
        p = QtGui.QPainter(self)
        bar = self.tabBar()
        p.fillRect(QtCore.QRect(0, 0, self.width(), bar.height()), self.shell.theme.color("bar"))
        p.setPen(self.shell.theme.color("edge"))
        p.drawLine(0, bar.height() - 1, self.width(), bar.height() - 1)

    def target(self, pos):
        """Where a drop at pos lands: on the tabs, among them; in the middle, after them
        (both as a tab); near an edge, split beside the group."""
        bar = self.tabBar()
        if pos.y() <= bar.geometry().bottom() + 2:
            at, x = gap(bar, pos.x() - bar.x())
            return "center", at, x
        zone = self.zone(pos)
        return zone, self.count(), gap(bar, 10 ** 6)[1]

    def taker(self, pos, m):
        """The panel whose tab is at pos if it takes what is dragged (files or media onto
        a bin's tab), else None."""
        bar = self.tabBar()
        i = bar.tabAt(bar.mapFrom(self, pos))
        inst = getattr(self.widget(i), "instance", None) if i >= 0 else None
        return (i, inst) if inst is not None and getattr(inst, "can_take", lambda m: False)(m) else None

    def dragEnterEvent(self, e):
        m = e.mimeData()
        if m.hasFormat(MIME):
            e.acceptProposedAction()
        elif any(getattr(getattr(self.widget(i), "instance", None), "can_take", lambda m: False)(m) for i in range(self.count())):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if not e.mimeData().hasFormat(MIME):
            t = self.taker(e.position().toPoint(), e.mimeData())
            if t is None:
                self.shell.area.hide()
                return e.ignore()
            e.acceptProposedAction()
            bar = self.tabBar()
            self.shell.area.show_at(bar, bar.tabRect(t[0]))
            return
        e.acceptProposedAction()
        side = self.page_edge(e.position().toPoint())
        if side is not None:  # beside the whole page, along the window's edge
            self.shell.area.show_at(*self.page_rect(side))
            self.shell.caret.hide()
            if self.guided():
                self.shell.guides.show_for(self, ("edge", side))
            return
        zone, _, x = self.target(e.position().toPoint())
        self.shell.area.show_at(self, self.zone_rect(zone))
        if self.guided():
            self.shell.guides.show_for(self, zone)
        if zone == "center":
            bar = self.tabBar()
            self.shell.caret.show_at(bar, caret(bar, x))
        else:
            self.shell.caret.hide()

    def dragLeaveEvent(self, e):
        self.shell.hide_marks()

    def dropEvent(self, e):
        self.shell.hide_marks()
        if not e.mimeData().hasFormat(MIME):  # onto a panel's tab: that panel takes it
            t = self.taker(e.position().toPoint(), e.mimeData())
            if t is None:
                return e.ignore()
            e.setDropAction(QtCore.Qt.DropAction.CopyAction)
            e.accept()
            self.setCurrentIndex(t[0])
            t[1].take(e.mimeData())
            return
        panel_id = bytes(e.mimeData().data(MIME)).decode()
        e.acceptProposedAction()
        anchor = self.widget(0).panel["id"]
        side = self.page_edge(e.position().toPoint())
        if side is not None:
            to = {"edge": side, "next_to": anchor}
            QtCore.QTimer.singleShot(0, lambda: self.shell.move(panel_id, to))
            return
        zone, at, _ = self.target(e.position().toPoint())
        to = {"next_to": anchor, "zone": zone} | ({"at": at} if zone == "center" else {})
        QtCore.QTimer.singleShot(0, lambda: self.shell.move(panel_id, to))


class PageBar(QtWidgets.QTabBar):
    """A window's page tabs. A panel dragged between two tabs (or past the last) and
    dropped makes a page of its own there; held over a tab, that page opens so the panel
    can be dropped into it."""

    SPRING_MS = 500
    EDGE = 0.2  # of a tab's width at each side that counts as the gap beside it

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("pages")  # drawn apart from the panels' tabs (theme.ThemeStyle)
        self.setDrawBase(False)
        self.setMovable(True)
        self.setAcceptDrops(True)
        self.setExpanding(False)
        self.spring = QtCore.QTimer(singleShot=True, interval=self.SPRING_MS)
        self.spring.timeout.connect(lambda: self.setCurrentIndex(self.spring_tab))
        self.spring_tab = -1

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        th = self.window_.shell.theme
        p.fillRect(self.rect(), th.color("bar"))
        if not th.size("page_pill"):  # pages as buttons of their own stand on the bar with no line under them
            p.fillRect(QtCore.QRect(0, self.height() - 2, self.width(), 2), th.color("edge"))
        p.end()
        super().paintEvent(e)

    def over(self, x):
        """("open", tab) over a tab's middle, else ("gap", place, marker x)."""
        i = self.tabAt(QtCore.QPoint(x, self.height() // 2))
        if i >= 0:
            r = self.tabRect(i)
            if r.left() + self.EDGE * r.width() <= x <= r.right() - self.EDGE * r.width():
                return "open", i, None
        at, mx = gap(self, x)
        return "gap", at, mx

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if not e.mimeData().hasFormat(MIME):
            return
        e.acceptProposedAction()
        shell = self.window_.shell
        kind, i, x = self.over(e.position().toPoint().x())
        if kind == "open":
            shell.caret.hide()
            shell.area.show_at(self, self.tabRect(i))
            if i != self.currentIndex() and i != self.spring_tab:
                self.spring_tab = i
                self.spring.start()
        else:
            self.spring.stop()
            self.spring_tab = -1
            shell.area.hide()
            shell.caret.show_at(self, caret(self, x))

    def dragLeaveEvent(self, e):
        self.spring.stop()
        self.spring_tab = -1
        self.window_.shell.hide_marks()

    def dropEvent(self, e):
        self.spring.stop()
        self.spring_tab = -1
        shell = self.window_.shell
        shell.hide_marks()
        panel_id = bytes(e.mimeData().data(MIME)).decode()
        e.acceptProposedAction()
        kind, i, _ = self.over(e.position().toPoint().x())
        if kind == "open":  # dropped on the tab itself: into that page, as move-to-page does
            to = (self.window_.index, i)
            QtCore.QTimer.singleShot(0, lambda: shell.to_page(panel_id, *to))
        else:
            to = {"page": self.window_.index, "at": i}
            QtCore.QTimer.singleShot(0, lambda: shell.move(panel_id, to))

    def contextMenuEvent(self, e):
        i = self.tabAt(e.pos())
        if i >= 0:
            self.window_.shell.page_menu(self.window_.index, i, e.globalPos())


class Window(QtWidgets.QMainWindow):
    def __init__(self, shell, index):
        super().__init__()
        self.shell, self.index = shell, index
        self.placed = None  # (screen, [x, y, w, h]) where place() last put it, in the screen's pixels
        self.setWindowTitle("editbrain")
        self.setAcceptDrops(True)
        body = QtWidgets.QWidget()
        # The tool strip (main window) down the left, then the pages: in the window's
        # body, not a toolbar, so it never moves and is no part of the toolbars' state.
        self.across = QtWidgets.QHBoxLayout(body)
        self.across.setContentsMargins(0, 0, 0, 0)
        self.across.setSpacing(0)
        column = QtWidgets.QWidget()
        self.across.addWidget(column, 1)
        v = QtWidgets.QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.pages = PageBar(self)
        self.stack = QtWidgets.QStackedWidget()
        v.addWidget(self.pages)
        v.addWidget(self.stack, 1)
        self.column = v  # a bar may go over the pages (generating.py: a shot being made here)
        self.setCentralWidget(body)
        self.titles = []  # each page's own title, if it has one
        self.pages.currentChanged.connect(self._page)
        self.pages.tabMoved.connect(self._moved)
        # The window's tips ("Stop play to resize" among them): a child window of this
        # one, as a window of its own costs 160 to 250 ms to show while the engine
        # presents into the monitors; kept clear of the monitors' pictures (show_tip).
        self.tip = QtWidgets.QLabel(TX.tr(STOP_TO_RESIZE), self)
        self.tip.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
        self.tip.setBackgroundRole(QtGui.QPalette.ColorRole.ToolTipBase)
        self.tip.setForegroundRole(QtGui.QPalette.ColorRole.ToolTipText)
        self.tip.setAutoFillBackground(True)
        self.tip.setMargin(5)
        self.tip.adjustSize()
        self.tip.winId()  # its window made now, not when first shown
        self.tip.hide()
        if index == 0:
            shell.menus(self)
            _buttons.make_toolbars(shell, self)
            from .tool_strip import ToolStrip
            self.tool_strip = ToolStrip(shell, self)
            # Made now, at a fixed height: one made by the first message, or growing
            # for it, would resize the monitors above it.
            self.statusBar().setSizeGripEnabled(False)
            self.fit_status()
            # The production's AI policy, at the foot (ai_policy_ui.py).
            self.ai_badge = _ai_policy_ui.Badge(shell, self.statusBar())
            self.statusBar().addPermanentWidget(self.ai_badge)
            self.ai_badge.refresh()

    def _page(self, i):
        if i >= 0:
            self.stack.setCurrentIndex(i)
        self.shell.changed()

    def _moved(self, a, b):
        w = self.stack.widget(a)
        self.stack.removeWidget(w)
        self.stack.insertWidget(b, w)
        self.titles.insert(b, self.titles.pop(a))
        self.stack.setCurrentIndex(self.pages.currentIndex())
        self.shell.changed()

    def set_pages(self, pages, current):
        while self.pages.count():
            self.pages.removeTab(0)
        while self.stack.count():
            w = self.stack.widget(0)
            self.stack.removeWidget(w)
            # Out of the window at once, not only when it is deleted: until then it would
            # still be found among the window's (its stacks, say).
            w.hide()
            w.setParent(None)
            w.deleteLater()
        self.titles = [p.get("title", "") for p in pages]
        for p in pages:
            self.stack.addWidget(self.shell.build(p["root"]))
            self.pages.addTab(L.page_title(p))
        current = max(0, min(current, len(pages) - 1))
        self.pages.setCurrentIndex(current)
        self.stack.setCurrentIndex(current)
        for g in self.findChildren(Group):  # in its window now: tools with no strip here keep their tabs
            if g.tools:
                g.fit_bars()

    def place(self, w):
        """Put the window where the layout says: on its screen (else the first), at its
        place within that screen, in its state."""
        screens = {s.name(): s for s in QtGui.QGuiApplication.screens()}
        screen = screens.get(w["screen"], QtGui.QGuiApplication.primaryScreen())
        g = screen.geometry()
        x, y, width, height = (round(v / screen.devicePixelRatio()) for v in w["geometry"])  # kept in the screen's pixels
        self.placed = (screen.name(), list(w["geometry"]))
        shown = self.isVisible()
        # Under Hyprland, this process's windows before this one shows (hyprland.py).
        before = None if shown or not _hyprland.here() else _hyprland.ours()
        if shown or _hyprland.here():
            self.showNormal()
        else:
            # Not shown before it has its size: shown first, it is at a size of the desktop's
            # choosing for a moment, and that can be what a maximized window remembers as its
            # own and goes back to.
            self.setWindowState(self.windowState() & ~(QtCore.Qt.WindowMaximized | QtCore.Qt.WindowFullScreen))
        if self.windowHandle() is None:
            self.create()
        self.windowHandle().setScreen(screen)
        self.setGeometry(QtCore.QRect(g.x() + x, g.y() + y, width, height))
        state = {"maximized": self.showMaximized, "full_screen": self.showFullScreen}.get(w["state"], self.show)
        if _hyprland.here():
            # Hyprland ignores the screen asked for and a maximize: the window is moved there
            # once shown (not a checks' shell's), its state applied after (hyprland.py).
            # Elsewhere, as asked.
            self.show()
            _hyprland.to_screen(self, screen.name() if _hyprland.active() else None, before, state, w["state"],
                                QtCore.QRect(g.x() + x, g.y() + y, width, height))
            return
        state()

    def snapshot(self):
        screen = self.screen()
        g = screen.geometry()
        r = self.normalGeometry() if self.isMaximized() or self.isFullScreen() else self.geometry()
        state = "full_screen" if self.isFullScreen() else "maximized" if self.isMaximized() else "normal"
        pages = []
        for i in range(self.stack.count()):
            p = {"root": snapshot(self.stack.widget(i))}
            if self.titles[i]:
                p["title"] = self.titles[i]
            pages.append(p)
        k = screen.devicePixelRatio()
        geometry = [round(v * k) for v in (r.x() - g.x(), r.y() - g.y(), r.width(), r.height())]
        # Within 2 pixels of where it was put: kept as put. At 125% or 150% a place can
        # fall on half a pixel, and a desktop at 200% (Hyprland) moves an odd pixel to an
        # even one: kept as read, the window crept 2 pixels at every change of size.
        asked = self.placed
        if asked and asked[0] == screen.name() and all(abs(a - b) <= 2 for a, b in zip(geometry, asked[1])):
            geometry = list(asked[1])
        out = {"screen": screen.name(), "geometry": geometry,
               "state": state, "page": self.pages.currentIndex(), "pages": pages}
        bars, where = _buttons.snapshot_toolbars(self)
        if bars is not None:
            out["toolbars"], out["toolbar_state"] = bars, where
        strip = getattr(self, "tool_strip", None)
        if strip is not None and strip.compact:
            out["tool_strip"] = False
        return out

    # Over the window where nothing can land (the menu bar, a divider): the drop does
    # nothing, rather than make a window of its own.
    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.setDropAction(QtCore.Qt.DropAction.CopyAction)
            e.accept()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            self.shell.hide_marks()
            e.setDropAction(QtCore.Qt.DropAction.CopyAction)
            e.accept()

    def dropEvent(self, e):
        e.setDropAction(QtCore.Qt.DropAction.CopyAction)
        e.accept()

    def fit_status(self):
        sb = self.statusBar()
        sb.setFixedHeight(sb.fontMetrics().height() + 8)

    def hold(self, on):
        """Held at its size (the smallest and largest the window manager may make it),
        or let go."""
        _buttons.hold(self, on)
        if on:
            self.was = (self.minimumSize(), self.maximumSize())
            # In the display's own pixels: Qt's, rounded from its own, can be a pixel
            # off at 150%, and the window manager moving the window to fit stalled play.
            _xhints.hold(self)
        elif getattr(self, "was", None):
            self.setMinimumSize(self.was[0])
            self.setMaximumSize(self.was[1])
            self.was = None

    def moveEvent(self, e):
        super().moveEvent(e)
        self.shell.changed()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.shell.changed()

    def showEvent(self, e):
        super().showEvent(e)
        if os.name == "nt" and self.index == 0:
            # The main window marked, as the others have its title: what scripts\launch.py
            # --stop closes (as Quit) before an installer replaces or removes the release.
            import ctypes
            ctypes.windll.user32.SetPropW(ctypes.c_void_p(int(self.winId())), "editbrain.main", ctypes.c_void_p(1))

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QtCore.QEvent.Type.WindowStateChange:
            self.shell.changed()

    def closeEvent(self, e):
        if self.shell.building or self.shell.quitting:
            return
        if self.index == 0:
            # Closing the main window is Quit: the engine stops too (Ctrl+C or a kill
            # quits the shell alone, as scripts and the Assistant ask).
            if not self.shell.quit(stop_engine=True):  # asked, and not quitting (or quitting once jobs finish)
                e.ignore()
        else:
            e.ignore()
            QtCore.QTimer.singleShot(0, lambda: self.shell.apply(L.close_window(self.shell.snapshot(), self.index)))


class Stack(QtWidgets.QStackedWidget):
    """The bin area and the tools over it (a layout "stack"): one showing at a time, in
    the same place, so showing a tool resizes nothing."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        shell.made_stacks.append(self)  # Shell.stacks: no search of the windows' widgets
        self.currentChanged.connect(lambda _: shell.tools_changed())

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super().minimumSizeHint()

    def tool_groups(self):
        """The groups of the tools' side."""
        w = self.widget(1)
        return ([w] if isinstance(w, Group) else w.findChildren(Group)) if w is not None else []


def folded_node(w):
    """Whether `w` is what a folded group's strip stands for (hidden for that, not closed)."""
    from editbrain_shell.maximize import PanelFold
    sp = w.parentWidget()
    return isinstance(sp, QtWidgets.QSplitter) and any(isinstance(sp.widget(i), PanelFold) and sp.widget(i).hidden is w for i in range(sp.count()))


def snapshot(w):
    if isinstance(w, Stack):
        node = {"split": "stack", "sizes": [1, 1], "children": [snapshot(w.widget(i)) for i in range(w.count())]}
        if w.isHidden() and not folded_node(w):
            node["closed"] = True
        return node
    if isinstance(w, Group):
        return {"tabs": [w.widget(i).panel for i in range(w.count())], "current": w.currentIndex()}
    from editbrain_shell.maximize import FoldStrip, PanelFold
    every = [w.widget(i) for i in range(w.count())]
    kids = [x for x in every if not isinstance(x, FoldStrip)]  # a maximized panel's strips, and the folded Bins list's, aren't the layout
    if len(kids) == 1:  # left with one (the open bins' group closed beside the tree): that one
        return snapshot(kids[0])
    horizontal = w.orientation() == QtCore.Qt.Orientation.Horizontal
    # A panel maximized: the sizes it puts back are kept, not the ones it shows meanwhile.
    kept = getattr(w, "kept_sizes", None)
    had = [x for x in every if type(x) is not FoldStrip] if kept else every  # what the sizes are of
    sizes = dict(zip(had, kept or w.sizes()))
    for fold in [x for x in every if isinstance(x, PanelFold) and x.hidden in sizes]:
        # A group folded: the layout keeps the size it opens to, taken from the biggest
        # showing beside it as opening does, so the sizes are those of the group open.
        shown = [x for x in kids if not x.isHidden()]
        closed = getattr(w, "closed_from", None)  # closed to its strips: its sizes as it was, open
        long = closed[2] if closed else sum(w.sizes())
        if shown:
            widest = max(shown, key=lambda x: sizes.get(x, 0))
            sizes[widest] = max(sizes.get(widest, 0) - (fold.open_size(long) - sizes.get(fold, 0)), 1)
        sizes[fold.hidden] = fold.open_size(long)
    if getattr(w, "closed_from", None):
        # Every panel folded: the one folded last had taken the room of those before it,
        # so its share is of what they leave.
        hidden = [x.hidden for x in every if isinstance(x, PanelFold) and x.hidden in sizes]
        over = sum(sizes[x] for x in hidden) - w.closed_from[2]
        if hidden and over > 0:
            widest = max(hidden, key=lambda x: sizes[x])
            sizes[widest] = max(sizes[widest] - over, 1)
    for part in [x for x in kids if getattr(x, "closed_from", None) is not None and x in sizes]:
        # A split closed to its strips: the layout keeps how long it was, taken from the
        # biggest showing beside it, as its panels' folds do.
        was = int(round(part.closed_from[0] * sum(w.sizes()) / part.closed_from[1]))
        shown = [x for x in kids if x is not part and showing(x)]
        if shown:
            widest = max(shown, key=lambda x: sizes.get(x, 0))
            sizes[widest] = max(sizes.get(widest, 0) - (was - sizes.get(part, 0)), 1)
        sizes[part] = was
    sizes = [sizes.get(x, 0) for x in kids]
    return {"split": "h" if horizontal else "v", "sizes": sizes, "children": [snapshot(k) for k in kids]}


class Handle(QtWidgets.QSplitterHandle):
    """A divider. Dragged, the two panels touching it change. Grabbed where it meets
    dividers the other way (the cursor shows four arrows there), it moves them all, and
    the panels on each side of each share the change in proportion, so source and
    record beside the bins keep their sizes relative to each other; with Shift held,
    a corner drag too changes only the panels touching each divider."""

    REACH = 8  # pixels from a crossing that count as the corner

    def __init__(self, orientation, splitter):
        super().__init__(orientation, splitter)
        self.setMouseTracking(True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover)  # drawn lighter under the mouse
        self.held = []
        self.shift = False

    def crossing(self, pos):
        """Every other divider meeting at a corner within reach of a point on the
        screen: those the other way, and where four panels meet, the one carrying on
        this one's line beyond the crossing. None if no divider crosses here."""
        near = []
        for h in self.window().findChildren(Handle):
            if h is not self and h.isVisible():
                r = QtCore.QRect(h.mapToGlobal(QtCore.QPoint(0, 0)), h.size()).adjusted(-self.REACH, -self.REACH, self.REACH, self.REACH)
                if r.contains(pos):
                    near.append(h)
        return near if any(h.orientation() != self.orientation() for h in near) else []

    def along(self, point):
        return point.x() if self.orientation() == QtCore.Qt.Orientation.Horizontal else point.y()

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton or self.window().shell.refused(self, e.globalPosition().toPoint()):
            return
        g = e.globalPosition().toPoint()
        corner = self.crossing(g)
        self.shift = not corner or bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        # Each divider moved, with its splitter's sizes and where it was when grabbed.
        self.held = [(h, h.splitter().sizes(), h.along(h.splitter().mapFromGlobal(g)), h.along(h.pos()))
                     for h in [self] + corner]

    def mouseMoveEvent(self, e):
        g = e.globalPosition().toPoint()
        if not e.buttons():
            self.setCursor(QtCore.Qt.CursorShape.SizeAllCursor if self.crossing(g) else
                           QtCore.Qt.CursorShape.SplitHCursor if self.orientation() == QtCore.Qt.Orientation.Horizontal
                           else QtCore.Qt.CursorShape.SplitVCursor)
            return
        shell = self.window().shell
        if shell.playing:  # refused, or play started mid-drag: the divider stays
            shell.refused(self, g)
            return
        if not self.held:
            return
        shell.resizing(True)
        neighbours = self.shift or bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        for h, sizes, grabbed, was in self.held:
            sp = h.splitter()
            delta = h.along(sp.mapFromGlobal(g)) - grabbed
            if neighbours:
                sp.setSizes(sizes)
                sp.move_handle(sp.indexOf(h), was + delta)
            else:
                sp.share(sp.indexOf(h), sizes, delta)

    def mouseReleaseEvent(self, e):
        if self.held:
            self.held = []
            self.window().shell.resizing(False)


def showing(w):
    """Whether a split's part shows a panel: not hidden, not a fold's strip, and not a
    split closed to its strips (every panel in it folded)."""
    from editbrain_shell.maximize import FoldStrip
    return not w.isHidden() and not isinstance(w, FoldStrip) and getattr(w, "closed_from", None) is None


class Splitter(QtWidgets.QSplitter):
    MIN = 60  # pixels a panel keeps when the space is shared out

    def createHandle(self):
        return Handle(self.orientation(), self)

    def move_handle(self, index, pos):
        self.moveSplitter(pos, index)

    def least(self, i):
        m = self.widget(i).minimumSizeHint()
        return max(self.MIN, m.width() if self.orientation() == QtCore.Qt.Orientation.Horizontal else m.height())

    def fixed(self, i):
        """Whether panel i keeps its size when a corner drag shares out the space: a bar
        of buttons, which is as tall (or wide) as its buttons, not a share."""
        w = self.widget(i)
        return isinstance(w, Group) and w.count() > 0 and all(w.widget(j).panel["kind"] in BAR_KINDS for j in range(w.count()))

    def share(self, index, sizes, delta):
        """Move divider `index` by delta from where it was with `sizes`, the panels on
        each side growing or shrinking in proportion to their sizes; bars of buttons keep
        theirs. A panel smaller than its least already stops the move only shrinking it
        further, never jumping it to its least."""
        sides = [list(range(index)), list(range(index, len(sizes)))]
        grow = [[i for i in side if not self.fixed(i)] for side in sides]
        b, a = (sum(sizes[i] for i in g) for g in grow)
        if not b or not a:
            return
        lo = min(0, max([self.least(i) * b / max(sizes[i], 1) - b for i in grow[0]] + [-b]))
        hi = max(0, min([a - self.least(i) * a / max(sizes[i], 1) for i in grow[1]] + [a]))
        delta = max(lo, min(hi, delta))
        new = list(sizes)
        for i in grow[0]:
            new[i] = sizes[i] * (b + delta) / b
        for i in grow[1]:
            new[i] = sizes[i] * (a - delta) / a
        whole = [round(x) for x in new]
        whole[grow[1][-1]] += sum(sizes) - sum(whole)
        self.setSizes(whole)
        self.splitterMoved.emit(sum(whole[:index]), index)


TOOL_HOLD_S = 0.3  # a timeline tool's key held this long gives the tool only until it is let go

# The timeline's keys that are live in trim mode whatever panel has the focus.
TRIM_KEYS = {"timeline.trim_left_1", "timeline.trim_right_1", "timeline.trim_left_10", "timeline.trim_right_10",
             "timeline.side_out", "timeline.side_in", "timeline.side_both"}


class Keys(QtCore.QObject):
    """Every key press, looked up in the keymap before any widget sees it, and every
    click, which focuses the panel it lands in. A text field keeps its keys, all but
    the palette's; a menu or dialog open keeps them all. Transport keys go to the
    engine pressed and let go (KeyInput), to be played as its own keys are."""

    TEXT = (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit, QtWidgets.QAbstractSpinBox)

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.down = set()  # transport keys the engine has been sent as pressed, by scan code
        self.tool_keys = {}  # scan code -> (when pressed, the timeline tool before): a tool's key down
        self.trim_stop = set()  # stop keys (K) down while edit points are chosen: let go, a trim by playing is made

    def let_go(self, key=None):
        """Tell the engine a transport key is let go (None: all of them)."""
        for k in [k for k in self.down if key is None or k == key]:
            self.down.discard(k)
            try:
                self.shell.engine.key_input(None, k, pressed=False)
            except Exception as e:  # noqa: BLE001
                self.shell.say(str(e))

    _WANTED = frozenset((QtCore.QEvent.Type.Hide, QtCore.QEvent.Type.DragEnter, QtCore.QEvent.Type.Drop, QtCore.QEvent.Type.MouseButtonPress,
                         QtCore.QEvent.Type.ApplicationStateChange, QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease,
                         QtCore.QEvent.Type.ShortcutOverride))

    def eventFilter(self, obj, e):
        t = e.type()
        if t not in self._WANTED:
            return False  # most events: one look, not seven (a panel built sends thousands)
        Ty = QtCore.QEvent.Type
        # The app's one Python filter (each event costs a call into Python, and building
        # a panel sends thousands): a menu hiding noted for panels' right-click fallback,
        # a drag from outside noted in drops.log and its files held as it enters (a drop
        # whose files read otherwise is given them: drops.settle), then the keys.
        if t == Ty.Hide:
            if isinstance(obj, QtWidgets.QMenu):
                _panels.MenuWatch.closed = time.monotonic()
            return False
        if t in (Ty.DragEnter, Ty.Drop):
            _drops.note(obj, e, t)
            return _drops.settle(obj, e, t)
        if t == Ty.MouseButtonPress and obj.isWidgetType():
            if self.shell.title_edit is not None:
                self.shell.title_edit.pressed_elsewhere(obj)
            _titler_monitor.pressed_elsewhere(self.shell, obj)
            self.shell.clicked(obj)
            return False
        if t == Ty.ApplicationStateChange and QtWidgets.QApplication.applicationState() != QtCore.Qt.ApplicationState.ApplicationActive:
            self.let_go()
            return False
        if t == Ty.ShortcutOverride:
            # Alt and a letter the keymap gives a command where the focus is (the bin map's
            # Alt+M) is the keymap's: accepted here, it comes as a key press, and the menu
            # bar's letter (Mark's M) doesn't take it and open its menu.
            if e.modifiers() == QtCore.Qt.KeyboardModifier.AltModifier and QtWidgets.QApplication.activePopupWidget() is None \
                    and QtWidgets.QApplication.activeModalWidget() is None:
                key = A.key_name(e)
                panel = self.shell.focused_panel()
                if key is not None and self.shell.binding(panel["kind"] if panel else None, key) is not None:
                    e.accept()
                    return True
            return False
        if t not in (Ty.KeyPress, Ty.KeyRelease):
            return False
        code = str(e.nativeScanCode() or e.key())
        if t == Ty.KeyRelease:
            if not e.isAutoRepeat():
                self.let_go(code)
                self.trim_key_up(code)
                self.tool_key_up(code)
                up = A.key_name(e)
                if up is not None:
                    _multicam.key_up(self.shell, up)
            return False
        app = QtWidgets.QApplication
        popup = app.activePopupWidget()
        if isinstance(popup, QtWidgets.QMenu) and e.key() == QtCore.Qt.Key.Key_F1 and not e.modifiers():
            return self.menu_help(popup)
        if popup is not None or app.activeModalWidget() is not None:
            return False
        key = A.key_name(e)
        if key is None:
            return False
        f = app.focusWidget()
        # An AI asking leave: Esc refuses (never anything that allows: a click only).
        if not isinstance(f, self.TEXT) and _ai_consent.key(self.shell, key):
            return True
        # An AI's preview showing: Enter keeps it, Esc drops it (not typing in a field).
        if not isinstance(f, self.TEXT) and _ai_preview.key(self.shell, key):
            return True
        # The multicam grid open: its number keys, Up and Down, Enter and Esc.
        if not isinstance(f, self.TEXT) and _multicam.key(self.shell, key):
            return True
        # Sync mode on: , . slip the sound, Enter makes the clip, Esc clears.
        if not isinstance(f, self.TEXT) and _syncmode.key(self.shell, key):
            return True
        # Typing a Titler title on a monitor's picture: the keyboard types.
        if not isinstance(f, self.TEXT) and _titler_monitor.key(self.shell, e):
            return True
        ed = self.shell.title_edit
        # Typing on a monitor's picture: the keyboard types, as in a text field.
        if ed is not None and ed.typing and not isinstance(f, self.TEXT):
            try:
                if ed.key(e):
                    return True
            except Exception as err:  # noqa: BLE001
                self.shell.say(f"title: {err}")
                return True
        # A key being pressed for the keymap, or typed into a chooser (its fields' own).
        w = f
        while w is not None and not w.isWindow():
            if w.property("editbrain_takes_keys"):
                return False
            w = w.parentWidget()
        if f is not None and f.property("editbrain_takes_keys"):
            return False
        sh = self.shell
        if key == "escape" and sh.screening is not None:  # Esc leaves full-screen playback first
            A.run(A.Context(sh, sh.focused_panel()), "shell.screening")
            return True
        if key == "escape" and not isinstance(f, self.TEXT):  # Esc in a tool: the bins again
            st = sh.tools_showing()
            if st is not None and f is not None and st.widget(1).isAncestorOf(f):
                sh.show_bins()
                return True
        panel = sh.focused_panel()
        b = sh.binding(panel["kind"] if panel else None, key)
        if _trim_view.mode(sh) and (panel is None or panel["kind"] != "timeline"):
            # Trim mode: the timeline's trim and side keys are live wherever the focus
            # is (a monitor's Trim mode button, a monitor's picture clicked to take a
            # side), as Avid's are while its trim mode is on.
            tb = sh.binding("timeline", key)
            if (tb if isinstance(tb, str) else (tb or {}).get("action")) in TRIM_KEYS:
                tlp = next((h.panel for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)
                if tlp is not None:
                    b, panel = tb, tlp
        if b is None:
            return False
        name = b if isinstance(b, str) else b.get("action")
        f = app.focusWidget()
        # A hidden one (the palette closed, its window gone) is typed into no more; a
        # page to read (Help's) is not typed into at all.
        typed = isinstance(f, self.TEXT) and not (isinstance(f, QtWidgets.QTextEdit) and f.isReadOnly())
        # (Sizing a panel's text is no typing: Ctrl and + with Help's search box focused.)
        if typed and f.isVisible() and name not in ("shell.palette", "help.context", "help.contents", "shell.text_larger", "shell.text_smaller", "shell.text_normal", "settings.back"):
            return False
        a = A.ACTIONS.get(name)
        if a is not None and a.engine_key and not (isinstance(b, dict) and b.get("args")):
            if a.engine_key in ("SHUTTLE_FORWARD", "SHUTTLE_BACK", "STOP") and self.trim_key(a, code, e.isAutoRepeat(), panel):
                return True
            if a.engine_key in ("STEP_FORWARD", "STEP_BACK") and not e.isAutoRepeat():
                # Avid's: a step with the arrow keys leaves trim mode (the trim selection
                # is kept as the last one: Alt+U).
                tl = A._trim_held(A.Context(sh, panel))
                if tl is not None:
                    try:
                        tl.leave_trim()
                    except Exception as err:  # noqa: BLE001
                        sh.say(f"trim: {err}")
            try:
                sh.engine.key_input(a.engine_key, code, pressed=True, repeat=e.isAutoRepeat())
                self.down.add(code)
                if not e.isAutoRepeat():
                    _trail.did("did", f"{a.title} ({name})")
            except Exception as err:  # noqa: BLE001
                sh.say(f"{a.title}: {err}")
            return True
        if not (e.isAutoRepeat() and a is not None and not a.repeat):
            if name.startswith("timeline.tool_") and not e.isAutoRepeat():
                # Held, a tool's key gives it until let go (tool_key_up); tapped, it stays.
                self.tool_keys[code] = (time.monotonic(), getattr(sh, "timeline_tool", "arrow"))
            A.run(A.Context(sh, panel), b)
        return True

    def trim_key(self, a, code, repeat, panel):
        """J, K or L pressed with edit points chosen in the timeline: trimming by playing
        (these keys went to the engine without the timeline hearing of them, so with
        cuts chosen they only played the sequence). J or L first
        puts the followed side's clip in the source monitor; the key then goes to the
        engine as ever, so it plays, and with K held steps a frame or plays slowly. K
        stops it, and letting go of K makes the trim (trim_key_up). True when the key is
        done with (the trim can't be played here, and said why)."""
        tl = A._trim_held(A.Context(self.shell, panel))
        if tl is None:
            return False
        if a.engine_key == "STOP":
            self.trim_stop.add(code)
            tl.stop_loop()
            return False
        if repeat:
            return False
        try:
            return tl.begin_play_trim() is False
        except Exception as err:  # noqa: BLE001
            self.shell.say(f"trim: {err}")
            return True

    def trim_key_up(self, code):
        """A stop key let go: with none still held, a trim being played is made."""
        if code not in self.trim_stop:
            return
        self.trim_stop.discard(code)
        if self.trim_stop:
            return
        for h in self.shell.widgets.values():
            tl = h.instance
            if h.panel["kind"] == "timeline" and tl is not None and getattr(tl, "play_trimming", None) is not None:
                try:
                    tl.stop_play_trim()
                except Exception as err:  # noqa: BLE001
                    self.shell.say(f"trim: {err}")

    def tool_key_up(self, code):
        """A timeline tool's key let go: held long enough, the tool before it again."""
        held = self.tool_keys.pop(code, None)
        if held is None:
            return
        t0, before = held
        sh = self.shell
        if time.monotonic() - t0 >= TOOL_HOLD_S and getattr(sh, "timeline_tool", "arrow") != before:
            A.run(A.Context(sh, sh.focused_panel()), f"timeline.tool_{before}")

    def menu_help(self, menu):
        """F1 in an open menu: the help of the item under the pointer or keys."""
        q = menu.activeAction()
        name = next((n for m, n in self.shell.menu_items if m is q), None) if q is not None else None
        name = name or menus.action_of(q)
        page = f"action/{name}" if name else menus.page_of(menu)
        while QtWidgets.QApplication.activePopupWidget() is not None:
            QtWidgets.QApplication.activePopupWidget().close()
        A.run(A.Context(self.shell, self.shell.focused_panel()), {"action": "help.show", "args": {"page": page or "start"}})
        return True


class Events(QtCore.QObject):
    """The engine's events the interface follows, brought to its thread, one
    subscription for the shell and every panel: preferences, the playhead (30 times a
    second while it moves), views (marks) and project steps."""
    event = QtCore.Signal(object)

    POSITIONS_HZ = 30
    TOPICS = ["preferences", "transport", "view", "project", "status"]

    def __init__(self, engine):
        super().__init__()
        self.stream = engine.subscribe(topics=self.TOPICS, positions_hz=self.POSITIONS_HZ)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            ev = self.stream.events.get()
            if ev is None:
                return
            self.event.emit(ev)


# How long after the shell is made it opens the last project: its windows drawn first.
START_AFTER_MS = 150
CHECKING = "EDITBRAIN_CHECK"  # set by the checks: nobody is there to answer a question
START_AS_USER = "EDITBRAIN_START_AS_USER"  # set by the start-up check: started as a person's is (the project before the windows)
UNANSWERED = []  # the questions put while checking, each canceled


def _unanswered_exit():
    if UNANSWERED:
        print(f"FAIL: {len(UNANSWERED)} question{'s' if len(UNANSWERED) != 1 else ''} put with nobody to answer, each canceled", flush=True)
        os._exit(1)


def unanswered_guard():
    """While checking, a dialog waiting for an answer is a failure, not a hang: it is
    named, canceled so the check goes on, and the check exits failed. (A check that
    expects a question answers it through Shell.answers, before any dialog.)"""
    if getattr(unanswered_guard, "timer", None) is not None:
        return
    import atexit

    def look():
        w = QtWidgets.QApplication.activeModalWidget()
        if w is None or not isinstance(w, QtWidgets.QDialog):
            return
        text = " / ".join(t for t in (l.text() for l in w.findChildren(QtWidgets.QLabel)) if t.strip())
        what = f"{w.windowTitle()!r}: {text}" if text else repr(w.windowTitle())
        UNANSWERED.append(what)
        print(f"  FAIL: a question was put with nobody to answer it, canceled: {what}", flush=True)
        w.reject()

    t = unanswered_guard.timer = QtCore.QTimer()
    t.setInterval(200)
    t.timeout.connect(look)
    t.start()
    atexit.register(_unanswered_exit)


def desktop_scaled():
    """How the desktop is scaled to the screen when it is ("HDMI-0 scaled by 0.75"),
    from xrandr: an output with a transform that is not 1 to 1. "" when it is not, or
    xrandr cannot say."""
    import subprocess
    try:
        out = subprocess.run(["xrandr", "--verbose"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    name = ""
    for line in out.splitlines():
        if " connected" in line:
            name = line.split()[0]
        elif line.strip().startswith("Transform:") and name:
            vals = line.split()[1:4]
            try:
                sx = float(vals[0])
            except (ValueError, IndexError):
                continue
            if abs(sx - 1.0) > 1e-3:
                return TX.tr("{name} scaled by {scale}", name=name, scale=f"{sx:.3g}")
            name = ""
    return ""


class Shell:
    LAYOUTS, KEYMAPS = LAYOUTS, KEYMAPS

    def __init__(self, engine):
        # The default interface (scripts/editbrain --default): its interface settings apart
        # from one's own, as first installed at its first start (interface.py).
        self.default_view = None
        if _interface.in_default():
            engine = self.default_view = _interface.DefaultView(engine)
            if os.environ.get(_interface.DEFAULT_ENV + "_STARTED") != "1":
                engine.start_fresh()
                os.environ[_interface.DEFAULT_ENV + "_STARTED"] = "1"  # a restart within it (a new size) keeps its changes
        self.engine = engine
        from . import speed as _speed
        _speed.use(engine)  # which clip time plays at a moment of an item is asked of it
        if os.environ.get(CHECKING):
            unanswered_guard()
        # PySide makes its enum types the first time one is used: the first brush of a
        # color costs 20-30 ms, paid here rather than by the first panel to draw one.
        QtGui.QBrush(QtGui.QColor("#000"))
        # Python's full garbage collection scans every object (60,000 and more once the
        # panels are up), 17-20 ms on this thread whenever it runs, a panel's first opening
        # among them. What the shell has a moment after it starts lives as long
        # as it does, so it is frozen out of the collector's way; later collections scan
        # only what came since.
        QtCore.QTimer.singleShot(1000, gc.freeze)
        self.focused = None  # the panel id last clicked
        self.last_focused = {}  # kind -> the panel of that kind focused last
        self.menu_items = []  # (QAction, action name): their keys shown, kept up to date
        self.menu_texts = {}  # id(QAction) -> the short title its menu gives it, kept when keys are shown
        self.windows = []
        self.doing = None  # what a long call is doing, for the busy notice ("Opening …")
        self.doing_till_free = False  # said until the shell is free a moment (projects.opening)
        self.made_stacks = []  # every Stack made (Shell.stacks)
        self.made_folds = []  # every strip a folded group stands as (Shell.folds)
        self.widgets = {}  # panel id -> its widget, kept across rebuilds
        self.building = False
        self.stopping_engine = False  # quitting stops the engine too (Quit and stop the engine)
        self.quitting = False  # Qt closes every window on the way out: let them
        self.sent = []  # layouts saved and not yet seen back on the stream
        self.held = False  # the windows held at their size while playing
        self.waiting = None  # a layout from the engine, used once play stops
        self.face = _shells.CLASSIC  # the face in use (shells/)
        self.blanked = False  # the panels told a drag is resizing them
        self.dividers_owed = False  # a theme's divider thickness, waiting for play to stop
        self.tip = None  # the window tip shown last (each window has its own)
        self.answers = []  # what a check answers ask() with, in turn
        self.title_edit = None  # the title being edited on a monitor (titles.Editing)
        self.transform_show = None  # the Inspector's item's Transform on the record monitor (transforming.Showing)
        self.mask_show = None  # the Inspector's chosen mask on the record monitor, with its tools (masking.Showing)
        self.key_pick = None  # the Keyer's eyedropper on the record monitor (keying.Picking)
        self.paint_show = None  # the paint tools on the record monitor (painting.Showing)
        self.screening = None  # full-screen playback's window, while it is up (screening.Screening)
        self.startup_prompt = None  # the prompt at startup asking which project, while it is up (startup.Prompt)
        self.expanded = None  # a panel expanded to fill its window: [(splitter, the widgets it hides)]
        self.quit_waiting = None  # a timer quitting once the renders and ingests finish
        self.tip_timer = QtCore.QTimer(singleShot=True, interval=TIP_MS)
        self.tip_timer.timeout.connect(lambda: self.tip and self.tip.hide())
        self.area, self.caret = Overlay(), Overlay(solid=True)
        self.guides = Guides(self)
        self.timer = QtCore.QTimer(singleShot=True, interval=SAVE_AFTER_MS)
        self.timer.timeout.connect(lambda: self.save(force=self.__dict__.pop("force_save", False)))
        self.monitor_states = {"record": panels.MonitorState(), "source": panels.MonitorState()}
        self.kind_errors = {}  # a panel kind whose file failed: the error
        self.kind_files = {}  # panel kind -> the file it came from
        self.file_kinds = {}  # file -> the panel kinds it registers
        self.panel_actions = set()  # actions the panel kinds add, by name
        # The interface's size: Qt's, set at start (__main__) and fixed for the process;
        # a change of the preference starts the shell again (relaunch), if it can.
        self.scale = int(os.environ.get(SCALE_ENV) or round(float(os.environ.get("QT_SCALE_FACTOR") or 1) * 100))
        self.relaunch = None  # set by __main__: start the shell again, once Qt has quit
        self.relaunching = False
        # Asked to quit (a signal; the main window closed or Quit while already quitting to
        # start again): never undone, so it wins over starting again at a new size whichever
        # comes first, even once the event loop has ended.
        self.quit_asked = False
        self.scale_owed = False  # a new scale, waiting for play to stop
        self.settings_window = None  # made the first time it is opened, then kept
        self.settings_came_from = None  # the panel focused before Settings came forward (its Escape)
        self.text_sizes = engine.preferences(panels.TEXT_SIZE).get(panels.TEXT_SIZE) or {}
        self.theme, self.theme_file = T.Theme(), None
        self.theme_watch = QtCore.QFileSystemWatcher()
        self.theme_timer = QtCore.QTimer(singleShot=True, interval=panels.RELOAD_AFTER_MS)  # an editor's save is often several writes
        self.theme_timer.timeout.connect(self.load_theme)
        self.theme_watch.fileChanged.connect(lambda _: self.theme_timer.start())
        self.load_theme(engine.preferences(T.THEME).get(T.THEME))
        _requests.tidy(engine)  # what a program that stopped while waiting left behind
        QtCore.QTimer.singleShot(0, lambda: _requests.show_connected(self))  # an AI already connected
        engine.set_preference("shell.theme_values", T.described())
        # One's own icons (icons.icons_dir): drawn again as files there come, change or go.
        self.icons_watch = QtCore.QFileSystemWatcher()
        self.icons_timer = QtCore.QTimer(singleShot=True, interval=panels.RELOAD_AFTER_MS)
        self.icons_timer.timeout.connect(self.icons_changed)
        self.icons_watch.directoryChanged.connect(lambda _: self.icons_timer.start())
        self.icons_watch.fileChanged.connect(lambda _: self.icons_timer.start())
        self.watch_icons()
        self.kinds = panels.Kinds(self)
        self.kinds.load_all()
        self.add_panel_actions()
        self.events = Events(engine)
        self.events.event.connect(self._event)
        _generate_ui.SHELL["shell"] = self  # the made clip's right-click asks the engine through it
        # A shot being made here already (the shell started again meanwhile): editing waits.
        try:
            making = engine.preferences(_generating.MAKING).get(_generating.MAKING)
        except Exception:  # noqa: BLE001
            making = None
        if making:
            QtCore.QTimer.singleShot(0, lambda: _generating.follow(self, making))
        # An ingest fast-tracked already (the shell started again meanwhile): editing waits.
        try:
            started = engine.status()
            if started.ingest_fast_track:
                QtCore.QTimer.singleShot(0, lambda: _generating.follow_fast(self, started))
        except Exception:  # noqa: BLE001
            pass
        try:
            for m in engine.status().monitors:
                self._monitor(ROLES.get(m.monitor), m.clip or m.sequence, m.frame, m.end_frame, (m.rate_num, m.rate_den), m.timecode_start)
                if ROLES.get(m.monitor):
                    self.monitor_states[ROLES[m.monitor]].moving = m.playing
                    self.monitor_states[ROLES[m.monitor]].sequence = m.sequence if m.session_open else 0
        except Exception as e:  # noqa: BLE001
            self.say(f"monitors: {e}")
        self.changes = {}
        km = engine.preferences(KEYMAP).get(KEYMAP)
        if km is not None and A.check(km):
            self.say(TX.tr("the saved keymap is not used: {problem}", problem=A.check(km)))
        elif km is not None:
            A.use_base(A.base_of(km))
            self.changes = A.changes_of(km)
            if "changes" not in km:  # kept whole, as before: kept as its changes from now on
                engine.set_preference(KEYMAP, {"changes": self.changes})
        self.keymap = A.applied(self.changes)
        self.publish_keys()
        self.publish_actions()
        try:
            _buttons.STATES.status(engine.status())
            tl = engine.preferences("timeline.")
            _buttons.STATES.snap = tl.get("timeline.snap") is not False
            _buttons.STATES.linked = tl.get("timeline.linked") is not False
            _buttons.STATES.tools_shown = tl.get("timeline.tools") is not False
        except Exception as e:  # noqa: BLE001
            self.say(f"buttons: {e}")
        self.palette_popup = Palette(self)
        self.keys = Keys(self)
        app = QtWidgets.QApplication.instance()
        app.installEventFilter(self.keys)  # keys, menus hiding, drags from outside (drops.log): one filter
        app.editbrain_menu_watch = True
        self.drop_watch = _drops.watch(app, install=False)
        saved = engine.preferences(LAYOUT).get(LAYOUT)
        problem = L.check(saved) if saved else TX.tr("none saved")
        if saved and problem:
            self.say(TX.tr("the saved layout is not used: {problem}", problem=problem))
        _starting.mark("settings and panels")  # not text
        self.project_path = None
        # The project first, the windows after. With the windows built and shown and the
        # project opened after, they stand undrawn, or drawn empty, for as long as that
        # takes. So the start-up
        # notice (busy_notice.begin, a process of its own, up since __main__) says what is
        # being done while the project opens with no window up; the windows are then built
        # once, on the open project, and the notice goes when they have drawn (started).
        after = None
        if not os.environ.get(CHECKING) or os.environ.get(START_AS_USER) == "1":
            _busy_notice.say(TX.tr("Starting editbrain…"), at=self.middle_of(saved if not problem else None), step="start")
            self.inventory()
            after = self.open_at_start(saved if not problem else None)
            if self.quitting:
                # Asked to quit (a script, the Assistant) while the prompt was up, before
                # any window: there is nothing to build, and the application's own loop,
                # which Quit ends, has not started.
                _busy_notice.ready()
                raise SystemExit(0)
        _busy_notice.say(TX.tr("Building the windows…"), step="windows")
        self.apply(saved if not problem else self.my_default(), place=True)
        self.force_save = True  # what was built, for anyone reading
        self.timer.start()
        _starting.mark("windows")
        if after is None:  # the checks: as they always have
            self.start_project()
        else:
            self.project_changed(show_edit=False)
            if not self.project_path:
                _projects_window.open_window(self)
            if after:
                QtCore.QTimer.singleShot(0, lambda: A.run(A.Context(self, self.focused_panel()), after))
        QtCore.QTimer.singleShot(START_AFTER_MS, self.started)
        QtCore.QTimer.singleShot(1500, self.ask_waiting)
        if not os.environ.get(CHECKING):  # a check asks no website: about_check starts it itself, at its own
            QtCore.QTimer.singleShot(_updates.START_AFTER_MS, lambda: _updates.at_start(self))
            QtCore.QTimer.singleShot(_whats_new.START_AFTER_MS, lambda: _whats_new.at_start(self))
        self.check_desktop_scale()

    def check_desktop_scale(self):
        """Warn, once a start, if the desktop is scaled to a fractional size (X drawing it
        larger and scaling it to the screen): that slows the monitors. Asked of xrandr in a
        thread, so the start never waits on it; off in Settings."""
        if not self.engine.preferences(A.WARN_SCALED).get(A.WARN_SCALED, True):
            return
        found = []
        threading.Thread(target=lambda: found.append(desktop_scaled()), daemon=True).start()
        poll = self.scale_poll = QtCore.QTimer(interval=250)  # kept: the shell is no QObject to own it
        tries = [0]

        def look():
            tries[0] += 1
            if found or tries[0] > 40:
                poll.stop()
                if found and found[0]:
                    self.warn_scaled(found[0])
        poll.timeout.connect(look)
        poll.start()

    def warn_scaled(self, how):
        text = TX.tr("The desktop is scaled to a fractional size ({how}). The screen is then drawn larger and shrunk to fit, "
                     "which slows editbrain's monitors: playback can miss frames.\n\nSet the desktop's scale to 100% in the "
                     "system's Display settings, and make editbrain bigger with its own Interface size "
                     "(Settings ▸ Appearance and scale) instead.", how=how)
        if self.ask(text, {"ok": TX.tr("OK"), "never": TX.tr("Don't warn again")}) == "never":
            self.engine.set_preference(A.WARN_SCALED, False)

    # Projects.

    def middle_of(self, layout):
        """The middle of where the first window will be (x, y in the shell's screen
        points), by the layout kept; None if there is none (the first screen's, then)."""
        try:
            w = (layout or {}).get("windows", [])[0]
            screens = {sc.name(): sc for sc in QtGui.QGuiApplication.screens()}
            screen = screens.get(w["screen"], QtGui.QGuiApplication.primaryScreen())
            g = screen.geometry()
            if w.get("state") in ("maximized", "full_screen"):
                return (g.center().x(), g.center().y())
            x, y, width, height = (v / screen.devicePixelRatio() for v in w["geometry"])
            return (round(g.x() + x + width / 2), round(g.y() + y + height / 2))
        except Exception:  # noqa: BLE001  (a layout of another shape: the first screen's middle)
            return None

    def open_at_start(self, layout):
        """Before any window: the project to start in opened, the start-up notice saying
        so. The last one, if Settings ▸ General ▸ At start says so (it does unless
        changed); otherwise, or if it didn't open, a window lists the projects to choose
        from (startup.choose). Returns what to do once the windows are up: "" (nothing),
        or a command to run (New project…)."""
        try:
            if self.engine.project(header=True).get("open"):  # the shell started again, the engine carrying on
                return ""
            how = self.engine.preferences(P.STARTUP).get(P.STARTUP) or "last"
            listed = self.engine.projects()["recent"] if how == "last" else []
        except Exception as e:  # noqa: BLE001  (never in the way of starting)
            self.say(TX.tr("at start: {problem}", problem=e))
            return ""
        recent = [r for r in listed if os.path.isfile(r)]
        reason = ""
        if how == "last" and listed and not recent:
            reason = TX.tr("The last project, {name}, isn't where it was ({folder}).", name=P.name_of(listed[0]), folder=os.path.dirname(listed[0]))
        path = recent[0] if recent else None
        while True:
            if path is None:
                from . import startup as _startup
                if not _startup.wanted():
                    return ""
                _busy_notice.step_aside()
                got = _startup.choose(self, reason, at=self.middle_of(layout))
                _starting.mark("choosing a project", waited=True)
                if got is None:
                    return ""
                if got[0] == "new":
                    return "project.new"
                path = got[1]
            _busy_notice.say(TX.tr("Opening {name}…", name=P.name_of(path)), step="project")
            try:
                with P.opening(self, path):
                    self.engine.open_project(path)
                _starting.mark(f"opening {P.name_of(path)}")
                if self.read_index(P.name_of(path)):
                    _starting.mark("reading its transcripts")  # not text
                return ""
            except Exception as e:  # noqa: BLE001
                self.say(TX.tr("{name} did not open: {problem}", name=P.name_of(path), problem=e))
                reason = TX.tr("{name} didn't open: {problem}", name=P.name_of(path), problem=e)
                path = None

    def inventory(self):
        """At start, behind the splash and before any project is open: the projects and
        the libraries in this machine's media locations read once, so what lists them
        after (which project to open, the Projects and libraries window, a clip's library looked up)
        is answered from what the engine keeps of that reading. Only their own files
        are read (a project's file, a library's catalog): no media folder is looked in.
        Nothing when the engine already has a project open (the shell started again)."""
        try:
            if self.engine.project(header=True).get("open"):
                return
            _busy_notice.say(TX.tr("Reading projects and libraries…"), step="inventory")
            found = self.engine.projects()
            libs = self.engine.libraries()
            n, m = len(found.get("projects") or found.get("recent") or []), len(libs)
            _busy_notice.say(f"{n:,} project{'s' if n != 1 else ''}, {m:,} librar{'ies' if m != 1 else 'y'}", step="inventory")
        except Exception as e:  # noqa: BLE001  (never in the way of starting)
            self.say(TX.tr("at start: {problem}", problem=e))
        _starting.mark("projects and libraries")  # not text

    # How long a project's transcripts may still be being read before the start-up
    # notice says so and waits for them, and how often it looks.
    INDEX_GRACE_S, INDEX_EVERY_S = 1.0, 0.25

    def read_index(self, name, say=None):
        """At start, with project `name` just opened and no window up yet: wait while
        the engine reads its transcripts (what each says, for the media listing, and the
        index of their words), the start-up notice saying how far it has got. They are
        read once on each machine, then only those that change, so most starts pass
        through here at once; a machine's first start on a feature reads thousands, and
        reading them behind the windows made the first minutes of work slow instead.
        True if it waited."""
        say = say or _busy_notice.say
        t0 = time.monotonic()
        most, waited = 0, False
        while True:
            try:
                st = self.engine.status()
            except Exception:  # noqa: BLE001  (never in the way of starting)
                return waited
            left = max(st.words_pending, st.summaries_reading)
            if left == 0:
                return waited
            if time.monotonic() - t0 >= self.INDEX_GRACE_S:
                most = max(most, left)
                waited = True
                say(TX.tr("Reading {name}'s transcripts: {done} of {total}…", name=name, done=f"{most - left:,}", total=f"{most:,}") if most > 1 else TX.tr("Reading {name}'s transcripts…", name=name))
            time.sleep(self.INDEX_EVERY_S)

    def started(self):
        """The windows are up and have drawn: the start-up notice goes (the watchdog's
        from here), and how long each stage took is written in the log."""
        _starting.mark("first draw")  # not text
        _busy_notice.ready()
        line = _starting.said()
        if line:
            _errors.log(line)

    def start_project(self):
        """With no project open: the last one opened again, or the Projects and libraries window, as
        the "shell.startup" preference says (the last one if not set). The checks' way
        (the windows first); a person's start is open_at_start."""
        p = self.engine.project(header=True)
        if not p.get("open"):
            how = self.engine.preferences(P.STARTUP).get(P.STARTUP) or "last"
            listed = self.engine.projects()["recent"] if how == "last" else []
            recent = [r for r in listed if os.path.isfile(r)]
            reason = ""
            if how == "last" and listed and not recent:
                reason = TX.tr("The last project, {name}, isn't where it was ({folder}).", name=P.name_of(listed[0]), folder=os.path.dirname(listed[0]))
            if recent:
                try:
                    with P.opening(self, recent[0]):
                        self.engine.open_project(recent[0])
                except Exception as e:  # noqa: BLE001
                    self.say(TX.tr("{name} did not open: {problem}", name=P.name_of(recent[0]), problem=e))
                    reason = TX.tr("The last project, {name}, didn't open: {problem}", name=P.name_of(recent[0]), problem=e)
            if not self.engine.project(header=True).get("open"):
                _projects_window.open_window(self)
                # Asked up front which project, rather than left with an empty editor.
                from . import startup as _startup
                QtCore.QTimer.singleShot(0, lambda: _startup.show(self, reason))
        self.project_changed(show_edit=False)

    def sync_title_files(self, bin_id, objects):
        """A bin's Titler titles and their .ebtitle files brought together by the engine
        (SyncTitleFiles), the first time the bin is read in this project (per bin, so
        opening a project doesn't read every bin): a file changed elsewhere taken in;
        said if any were. Left for the bin's next reading while a preview of ours is open."""
        done = self.__dict__.setdefault("_titles_synced", set())
        if bin_id in done:
            return
        titles = [o["id"] for o in objects if o.get("kind") == "editbrain.clip" and isinstance((o.get("props") or {}).get("editbrain.titler"), dict)]
        if not titles:
            done.add(bin_id)
            return
        st = self.engine.status()
        if st.HasField("preview") and st.preview.open:
            return
        done.add(bin_id)
        try:
            got = self.engine.sync_title_files(titles)
        except Exception as e:  # noqa: BLE001
            self.say(TX.tr("Title files: {problem}", problem=e))
            return
        if got.get("taken"):
            self.say(TX.trn("{n} title changed elsewhere taken in from its file", "{n} titles changed elsewhere taken in from their files", got["taken"]))
        if got.get("both"):
            self.say(TX.trn("{n} title changed here and elsewhere: this project's kept, the other saved beside it",
                            "{n} titles changed here and elsewhere: this project's kept, the other saved beside it", got["both"]))

    def project_changed(self, show_edit=True):
        """A project opened, closed or renamed: the windows say which, and the bins of the
        one before are closed (their ids mean other things here)."""
        # Only what it is: the whole project (every sequence) took 2.2 s of a feature project's
        # start to send, for its path.
        p = self.engine.project(header=True)
        path = p["path"] if p.get("open") else None
        if path and self.startup_prompt is not None:
            self.startup_prompt.close()
        if path != self.project_path:
            old = self.project_path
            self.project_path = path
            self._titles_synced = set()
            bins = [pid for pid in self.widgets if pid.startswith("bin-")]
            if old is not None and bins:
                self.close_in_place(bins)
            elif bins and path:
                # At start the layout's bin tabs are those of the project open when it was
                # saved: with another opened, the ones not in it are closed.
                ids = {pid: int(pid[4:]) for pid in bins if pid[4:].isdigit()}
                try:
                    here = {o["id"] for o in self.engine.objects(ids=list(ids.values())) if o["kind"] == "editbrain.bin"}
                except Exception:  # noqa: BLE001  (none of them is here)
                    here = set()
                gone = [pid for pid in bins if ids.get(pid) not in here]
                if gone:
                    self.close_in_place(gone)
        title = f"{P.name_of(path)} — editbrain" if path else "editbrain"
        for w in self.windows:
            w.setWindowTitle(title)
        _ai_policy_ui.refresh_badges(self)
        if show_edit and path:
            self.show_edit()
        self.projects_changed()

    def close_bins(self, ids):
        """Close open bins (their panel ids), and with each what is loaded from it: a monitor
        showing one of its clips or sequences is emptied, the timeline with it. Gives the
        monitors emptied."""
        e = self.engine
        emptied = []
        try:
            bins = [int(pid[4:]) for pid in ids if pid.startswith("bin-") and pid[4:].isdigit()]
            held = {i for o in (e.objects(ids=bins) if bins else []) for i in (o.get("props") or {}).get("editbrain.contents") or []}
            loaded = [r for r in ("source", "record") if self.monitor_states[r].target in held]
            if loaded:
                active = next((ROLES.get(m.monitor) for m in e.status().monitors if m.active), None)
                for role in loaded:
                    e.set_monitor(role)
                    e.close_session()
                    emptied.append(role)
                if active:
                    e.set_monitor(active)
        except Exception as ex:  # noqa: BLE001  (the bins still close)
            self.say(TX.tr("closing what was loaded from the bin: {problem}", problem=ex))
        self.close_in_place(ids)
        return emptied

    def close_in_place(self, ids):
        """Close panels where they are, nothing rebuilt (so the monitors are left alone),
        unless one is alone in its tab group: then the layout is made again without them."""
        for pid in [pid for pid in ids if pid in self.widgets and self.group_of(pid) is None]:
            h = self.widgets.pop(pid)  # in no group (a window of its own): closed where it is
            h._close()
            h.deleteLater()
        ids = [pid for pid in ids if pid in self.widgets]
        if not ids:
            self.changed()
            return
        groups = {pid: self.group_of(pid) for pid in ids}
        emptied = {g for g in groups.values() if g is not None and g.count() <= sum(1 for q in ids if groups[q] is g)}
        # The open bins' own group, emptied beside the tree: it goes where it is too.
        loose = {g for g in emptied if group_kinds(g) == {"bin"} and isinstance(g.parentWidget(), Splitter) and self.bin_area_of(g) is not None}
        if None in groups.values() or emptied - loose:
            layout = self.snapshot()
            for pid in ids:
                layout = L.close_panel(layout, pid)
            self.apply(layout)
            return
        for pid in ids:
            h = self.widgets.pop(pid)
            g = groups[pid]
            g.removeTab(g.indexOf(h))
            h._close()
            h.deleteLater()
        for g in loose:
            g.hide()
            g.setParent(None)
            g.deleteLater()
        self.tidy_folds()  # the last bin beside the folded list closed: the list again
        self.changed()

    def group_of(self, panel_id):
        g = self.widgets[panel_id].parentWidget()
        while g is not None and not isinstance(g, Group):
            g = g.parentWidget()
        return g

    def projects_changed(self):
        _projects_window.refresh(self)

    def show_projects(self):
        """The Projects and libraries window (projects_window.py)."""
        _projects_window.open_window(self)

    def show_edit(self):
        """Back to editing: the Bins panel shown and the timeline focused."""
        self.show_bins(focus=False)
        if any(h.panel["kind"] == "timeline" for h in self.widgets.values()):
            self.go_to_kind("timeline")

    # Building.

    def build(self, node):
        if "tabs" in node:
            g = Group(self)
            for t in node["tabs"]:
                w = self.widgets.get(t["id"]) or panels.Host(self, t)
                w.panel = t
                self.widgets[t["id"]] = w
                g.addTab(w, L.shown(t))
            g.setCurrentIndex(node["current"])
            return g
        if node["split"] == "stack":
            st = Stack(self)
            for c in node["children"]:
                st.addWidget(self.build(c))
            for g in st.tool_groups():
                g.tools = True
                g.fit_bars()
            if node.get("closed"):  # a face's bin column closed (Flow, Paper): the canvas has its width
                st.hide()
            return st
        s = Splitter(QtCore.Qt.Orientation.Horizontal if node["split"] == "h" else QtCore.Qt.Orientation.Vertical)
        s.setHandleWidth(self.theme.size("divider"))
        s.setChildrenCollapsible(False)
        for c in node["children"]:
            s.addWidget(self.build(c))
        s.setSizes([int(x) for x in node["sizes"]])
        s.splitterMoved.connect(lambda *_: self.changed())
        return s

    def apply(self, layout, place=False, wait=False):
        """Build the windows from a layout. place: also put existing windows where it
        says (else only new ones are placed, so a drag does not move the others).
        While playing the layout does not change, so no monitor is resized: refused
        at the mouse, or, with wait, used once play stops."""
        self.expanded = None
        # A search's results last only while open: one in a layout kept from before is left out.
        layout = L.lasting(layout, alive=lambda t: t.get("id") in self.widgets and (t.get("args") or {}).get("search") in _characters.FOUND)
        bars = (layout["windows"][0].get("toolbars") or {}) if layout.get("windows") else {}
        # Parked above the timeline, a toolbar is in the timeline's tool row: the band
        # panel only where there is no timeline (docs/design-guide.md).
        parked = any((b or {}).get("area") == "timeline" for b in bars.values())
        layout = L.place_bars(layout, band=parked and not any(p["kind"] == "timeline" for p in L.panels(layout)))
        layout = _shells.fitted(layout)  # a face's own needs (Flow's and Paper's bin column)
        layout = L.bins_and_tools(layout)
        if self.playing and self.windows:
            if self.only_pages(layout) and _shells.face_of(layout) == self.face:
                for win, w in zip(self.windows, layout["windows"]):
                    win.pages.setCurrentIndex(w["page"])
                self.waiting = None
            elif wait:
                self.waiting = (layout, place)
            else:
                self.refused()
            return
        self.building = True
        try:
            kept = {p["id"] for p in L.panels(layout)}
            for w in self.widgets.values():
                w.setParent(None)  # hidden: a monitor lets the engine go first
            for pid in list(self.widgets):
                if pid not in kept:
                    h = self.widgets.pop(pid)
                    h._close()
                    h.deleteLater()
            while len(self.windows) > len(layout["windows"]):
                self.windows.pop().deleteLater()
            for i, w in enumerate(layout["windows"]):
                new = i >= len(self.windows)
                if new:
                    self.windows.append(Window(self, i))
                win = self.windows[i]
                win.set_pages(w["pages"], w["page"])
                if i == 0:
                    _buttons.apply_toolbars(win, w.get("toolbars"), w.get("toolbar_state"))
                    if getattr(win, "tool_strip", None) is not None:
                        win.tool_strip.set_compact(w.get("tool_strip", True) is False)
                if new or place:
                    win.place(w)
        finally:
            self.building = False
        _shells.follow(self, layout)  # the face the layout is for, in place of the one before
        self.refold()
        self.tools_changed()  # the strip's buttons as the tools now are (one docked elsewhere, or back)

    # Changes.

    def snapshot(self):
        return _shells.snapshot(self, {"windows": [w.snapshot() for w in self.windows]})

    def changed(self):
        if not self.building:
            self.timer.start()
            self.bins_shown()

    def bins_shown(self):
        """The Bins panel shows which bins are open and which was used last."""
        for h in self.widgets.values():
            if h.panel["kind"] == "bins" and h.instance is not None and hasattr(h.instance, "mark_open"):
                h.instance.mark_open()

    def save(self, force=False):
        if self.building or self.quitting or not self.windows:
            return  # half built, or closed: nothing to keep
        # What is kept leaves out a search's results (they last only while open), and it
        # is that which comes back on the stream: compared as kept, or the shell took its
        # own save for someone else's layout and applied it, closing the results.
        layout = L.lasting(self.snapshot())
        c = canonical(layout)
        if force or c != getattr(self, "saved", None):
            self.saved = c
            self.sent.append(c)
            self.engine.set_preference(LAYOUT, layout)

    def _event(self, ev):
        """An engine event: the shell's own part first, then every panel's."""
        if self.default_view is not None:
            ev = self.default_view.event(ev)
            if ev is None:
                return
        if ev.HasField("project"):
            _bug_notes.follow(ev.project)
        if ev.HasField("preference"):
            p = ev.preference
            self._preference(p.key, p.value_json, p.removed)
        elif ev.HasField("transport"):
            self._transport(ev.transport)
            if self.title_edit is not None:
                self.title_edit.on_transport(ev.transport)
            _titler_monitor.on_transport(self, ev.transport)
        elif ev.HasField("project") and self.title_edit is not None:
            self.title_edit.on_project()
        elif ev.HasField("view"):
            v = ev.view
            self._view(v.target, v.key, v.value_json, v.removed)
        elif ev.HasField("status"):
            _sharing.holds(self).follow(ev.status)
            _progress.follow(self, ev.status)
            _faces.follow(self, ev.status)  # before the activity indicator, which reads it
            _activity.follow(self, ev.status)
            _jobs.follow(self, ev.status)
            _renders_cache.follow(self, ev.status)
            _plugins_ui.follow(self, ev.status)
            _media_places.follow(self, ev.status)
            _system_analytics.follow(self, ev.status)
            _generating.follow_fast(self, ev.status)
            _generate_ui.follow(self, ev.status)
        _buttons.on_event(self, ev)
        for h in list(self.widgets.values()):
            h.event_(ev)
        if self.settings_window is not None:
            self.settings_window.on_event(ev)

    def _preference(self, key, value_json, removed):
        if key.startswith(_requests.REQUEST):
            if not removed:
                _requests.handle(self, key, value_json)
            return
        if key == _requests.CONNECTED:
            _requests.show_connected(self, None if removed else json.loads(value_json))
            return
        if key == _ai_preview.PREVIEW:
            _ai_preview.follow(self, None if removed else json.loads(value_json))
            return
        if key == _ai_consent.CONSENT:
            _ai_consent.follow(self, _ai_consent.parse(value_json, removed))
            return
        if key == _generating.MAKING:
            _generating.follow(self, _generating.parse(value_json, removed))
            return
        if key == SCALE:
            self.rescale(desktop_scale() if removed else json.loads(value_json))
            return
        if key == panels.TEXT_SIZE:
            self.text_sizes = {} if removed else json.loads(value_json) or {}
            for h in list(self.widgets.values()):
                h.theme_changed()
            return
        if key == T.THEME:
            self.load_theme(None if removed else json.loads(value_json))
            return
        if key == panels.PANEL_PATHS:
            self.kinds.load_all()
            self.add_panel_actions()
            self.rebuild([h for h in self.widgets.values() if h.instance is None])
            return
        if key == KEYMAP:
            km = {"changes": {}} if removed else json.loads(value_json)
            problem = A.check(km)
            if problem:
                self.say(TX.tr("a keymap from the engine is not used: {problem}", problem=problem))
            else:
                A.use_base(A.base_of(km))
                self.changes = A.changes_of(km)
                self.keymap = A.applied(self.changes)
                self.publish_keys()
                self.show_keys()
            return
        if key != LAYOUT or removed:
            return
        c = canonical(json.loads(value_json))
        if c in self.sent:
            del self.sent[:self.sent.index(c) + 1]
            return
        layout = json.loads(value_json)
        problem = L.check(layout)
        if problem:
            self.say(TX.tr("a layout from the engine is not used: {problem}", problem=problem))
            return
        self.apply(layout, place=True, wait=True)

    # The monitors' bars.

    def _transport(self, t):
        role = ROLES.get(t.monitor)
        if role and t.session_open:
            self._monitor(role, t.clip or t.sequence, t.frame, t.end_frame, (t.rate_num, t.rate_den), t.timecode_start)
        elif role:
            self._monitor(role, 0, 0, 0, None, 0)
        if role:
            self.monitor_states[role].moving = t.session_open and t.motion_num != 0
            if t.session_open and t.motion_num != 0:
                _generating.on_transport(self)  # a shot being made here: playback waits
            self.monitor_states[role].speed = (t.motion_num, t.motion_den or 1) if t.session_open else (0, 1)
            was = self.monitor_states[role].sequence
            self.monitor_states[role].sequence = t.sequence if t.session_open else 0
            if role == "record" and self.monitor_states[role].sequence != was:
                _sharing.record_changed(self, was, self.monitor_states[role].sequence)
            self.hold(self.playing)

    # Playing: nothing the user does resizes a monitor.

    @property
    def playing(self):
        return any(st.moving for st in self.monitor_states.values())

    def hold(self, on):
        """Hold every window at its size, so the window manager does not resize it
        (its edges, maximize) while playing; let go after, and use any layout that
        came meanwhile."""
        if on == self.held:
            return
        self.held = on
        for w in self.windows:
            w.hold(on)
        if not on and self.dividers_owed:
            self.fit_dividers()
        if not on and self.scale_owed:
            self.rescale(self.engine.preferences(SCALE).get(SCALE) or desktop_scale())
        if not on and self.waiting:
            (layout, place), self.waiting = self.waiting, None
            self.apply(layout, place=place)

    def only_pages(self, layout):
        """Whether a layout differs from the one shown only in which page each window
        shows (and in dividers no monitor is beside): a page switch shows and hides
        monitors, but resizes none."""
        def strip(lay):
            # Dividers with no monitor among their panels move no monitor: a hidden
            # page's settle when it first shows.
            return canonical({**lay, "windows": [{**w, "page": 0, "pages": [{**p, "root": L.monitor_sizes(p["root"])} for p in w["pages"]]}
                                                 for w in lay["windows"]]})
        return strip(layout) == strip(self.snapshot())

    def fit_dividers(self):
        """Every divider as thick as the theme says. Qt measures one again only on a
        change of style, which a theme's values are not, so each is told. A change
        resizes the monitors, so while playing it waits until play stops."""
        if self.playing:
            self.dividers_owed = True
            return
        self.dividers_owed = False
        for w in self.windows:
            for sp in w.findChildren(Splitter):
                if sp.handleWidth() != self.theme.size("divider"):
                    sp.setHandleWidth(self.theme.size("divider"))

    def refused(self, widget=None, at=None):
        """Whether a resize is refused, playing: if so, said in a tip at the mouse (at
        `at`, the event's place on the screen, if given)."""
        if not self.playing:
            return False
        self.show_tip(TX.tr(STOP_TO_RESIZE), widget, at)
        return True

    def show_tip(self, text, widget=None, at=None):
        """A tip at the mouse saying `text` (and the status bar), for a moment. `at`: the
        mouse's place on the screen, if an event has it: asking the X server costs a round
        trip, and one held up by a window manager stall (60 to 90 ms) holds the shell up.
        A tip that would cover part of a monitor the engine presents into goes below it
        (or above, with no room below), at the mouse's x: covering one holds the shell
        80 to 110 ms, the display changing how it shows the monitor's picture."""
        win = widget.window() if widget is not None else QtWidgets.QApplication.activeWindow()
        if not isinstance(win, Window):
            win = self.windows[0]
        if self.tip is not win.tip and self.tip is not None:
            self.tip.hide()
        self.tip = win.tip
        if self.tip.text() != text:
            self.tip.setText(text)
            self.tip.adjustSize()
        if not self.tip.isVisible() or self.tip.property("said") != text:
            at = win.mapFromGlobal(at if at is not None else QtGui.QCursor.pos()) + QtCore.QPoint(14, 18)
            room = win.rect().bottomRight() - QtCore.QPoint(self.tip.width(), self.tip.height())
            at = QtCore.QPoint(min(at.x(), room.x()), min(at.y(), room.y()))
            at = self.clear_of_monitors(win, QtCore.QRect(at, self.tip.size()))
            self.tip.move(at)
            self.tip.setProperty("said", text)
            self.say(text)
            self.tip.raise_()
            self.tip.show()
        self.tip_timer.start()

    def clear_of_monitors(self, win, r):
        """Where a tip at `r` (in `win`) goes to cover no monitor's picture: where it is,
        else just below the picture it covers, else just above."""
        from editbrain.qt import Monitor as Picture

        pictures = [QtCore.QRect(p.mapTo(win, QtCore.QPoint(0, 0)), p.size()) for p in win.findChildren(Picture)
                    if p.isVisible() and getattr(p, "_engine", None) is not None]
        for _ in range(len(pictures)):
            hit = next((p for p in pictures if p.intersects(r)), None)
            if hit is None:
                break
            if hit.bottom() + 1 + r.height() <= win.height():
                r.moveTop(hit.bottom() + 1)
            elif hit.top() - r.height() >= 0:
                r.moveBottom(hit.top() - 1)
            else:
                break
        return r.topLeft()

    def resizing(self, on):
        """A drag resizing the panels has started or ended: the panels are told."""
        if on == self.blanked:
            return
        self.blanked = on
        for h in self.widgets.values():
            h.resizing(on)

    def _monitor(self, role, target, frame, end, rate, timecode_start):
        st = self.monitor_states.get(role)
        if st is None:
            return
        if target != st.target:
            st.mark_in = st.mark_out = None
            if target:
                try:
                    st.mark_in, st.mark_out = self.engine.marks(target)
                except Exception:  # noqa: BLE001  (gone already)
                    pass
        st.target, st.frame, st.end, st.timecode_start = target, frame, end, timecode_start
        if rate and rate[0] and rate[1]:
            st.rate = rate

    def _view(self, target, key, value_json, removed):
        if key not in (panels.MARK_IN, panels.MARK_OUT):
            return
        for st in self.monitor_states.values():
            if st.target == target:
                v = None if removed else json.loads(value_json)
                setattr(st, "mark_in" if key == panels.MARK_IN else "mark_out", v)

    # Panel kinds: loaded again when their file is saved.

    def reload_file(self, path):
        """Load a panel file again and rebuild every panel of its kinds where it is,
        each carrying its state; a panel of a kind that failed shows why."""
        path = os.path.abspath(path)
        old = set(self.file_kinds.get(path, []))
        hosts = [h for h in self.widgets.values() if h.panel["kind"] in old or h.panel["kind"] in self.kind_errors or h.instance is None]
        states = {id(h): h.state() for h in hosts}
        new = set(self.kinds.load(path, reload=True))
        self.add_panel_actions()
        hosts += [h for h in self.widgets.values() if h.panel["kind"] in new and h not in hosts]
        for h in hosts:
            h.build(states.get(id(h)))
        if path not in registry.failed:
            self.say(f"{os.path.basename(path)} reloaded: {len(hosts)} panel{'s' if len(hosts) != 1 else ''} rebuilt")

    def rebuild(self, hosts):
        for h in hosts:
            h.build(h.state())

    def add_panel_actions(self):
        """Each panel kind's actions, run on the focused panel of the kind (else the
        first one open)."""
        for name in self.panel_actions:
            A.ACTIONS.pop(name, None)
        self.panel_actions = set()
        for kind in registry.panels.values():
            for pa in kind.actions:
                if pa.name in A.ACTIONS:
                    self.say(TX.tr("panel {kind}: action {name} is already an action", kind=kind.kind, name=pa.name))
                    continue
                A.ACTIONS[pa.name] = A.Action(pa.name, pa.title_as, self._panel_runner(kind.kind, pa.method, pa.name), pa.doc_as, pa.repeat)
                self.panel_actions.add(pa.name)
        if hasattr(self, "palette_popup"):
            self.publish_actions()
        if hasattr(self, "changes"):  # the kinds' own keys may have changed
            self.keymap = A.applied(self.changes)
            self.publish_keys()
            self.show_keys()

    def _panel_runner(self, kind, method, name=""):
        def run(ctx, **args):
            # The panel it runs with (the one clicked, for a right-click menu), else the focused one.
            host = self.widgets.get(ctx.panel.get("id") or self.focused) if ctx.panel and ctx.panel["kind"] == kind else None
            host = host or self.widgets.get(self.last_focused.get(kind))  # the one used last
            host = host or next((h for h in self.widgets.values() if h.panel["kind"] == kind and h.instance is not None), None)
            if host is None or host.instance is None:
                raise RuntimeError(TX.tr("no {kind} panel is open", kind=kind))
            why = getattr(host.instance, "refuses", lambda _name: None)(name)
            if why:  # the panel can't do it now (the timeline's Source tab: nothing changes)
                raise RuntimeError(why)
            return getattr(host.instance, method)(**args)
        return run

    def publish_actions(self):
        self.engine.set_preference(ACTIONS, [{"name": a.name, "title": a.title, "doc": a.doc} for a in A.ACTIONS.values()])

    def binding(self, kind, key):
        """What `key` runs with a `kind` panel focused: the kind's section (the keys it
        binds itself, as changed), then anywhere."""
        return A.binding(self.keymap, kind, key)

    def publish_keys(self):
        try:
            if self.engine.preferences(KEYS).get(KEYS) != self.keymap:
                self.engine.set_preference(KEYS, self.keymap)
        except Exception as e:  # noqa: BLE001
            self.say(f"keys: {e}")

    # The theme.

    def watch_icons(self):
        """Watch the icons folder (made if it isn't there) and each file in it."""
        d = _icons.icons_dir()
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            return
        old = self.icons_watch.files() + self.icons_watch.directories()
        if old:
            self.icons_watch.removePaths(old)
        self.icons_watch.addPaths([d, *_icons.mine().values()])

    def icons_changed(self):
        """The icons folder changed: every icon read and drawn again, a file deleted or
        unreadable drawn as built in."""
        _icons.reload()
        self.watch_icons()
        for h in list(self.widgets.values()):
            h.theme_changed()
        _buttons.repaint(self)
        for w in self.windows:
            w.update()
        if self.settings_window is not None:
            self.settings_window.update()
        bad = _icons.check_all(self.theme)
        if bad:
            self.say(TX.tr("Icons drawn as built in, yours can't be read: {names}", names=", ".join(os.path.basename(p) for p in bad)))

    def load_theme(self, value=...):
        """Use the theme the preference names (... : the one in use, its file read
        again). A theme that is wrong is said, and the one in use kept."""
        if value is ...:
            value = self.engine.preferences(T.THEME).get(T.THEME)
        try:
            th, path = T.load(value)
        except ValueError as e:
            self.say(TX.tr("the theme is not used: {problem}", problem=e))
            return
        th = _shells.dressed(self, th)  # the face's own look laid over it
        self.theme, self.theme_file = th, path
        for f in self.theme_watch.files():
            self.theme_watch.removePath(f)
        if path:
            self.theme_watch.addPath(path)
        app = QtWidgets.QApplication.instance()
        th.apply(app)
        app.setProperty("drop_color", th.color("drop"))
        app.setProperty("drop_radius", th.size("tab_radius") if th.size("drop_guides") else 0)
        for h in list(self.widgets.values()):
            h.theme_changed()
        _buttons.repaint(self)
        QtCore.QTimer.singleShot(0, self.fit_dividers)  # after the colors: it resizes the monitors
        for w in self.windows:
            if w.index == 0:
                w.fit_status()
            w.update()
        for w in self.windows:
            w.tip.adjustSize()

    # Moving things.

    def move(self, panel_id, to):
        layout = self.snapshot()
        if "edge" in to and "on" not in to:  # beside the whole page the panel next_to is on
            where = L.find(layout, to["next_to"])
            if where is None:
                return
            to = {"edge": to["edge"], "on": list(where[:2])}
        elif to.get("next_to") is not None and L.find(layout, to["next_to"]) is None:
            return  # dropped on a panel a face keeps out of the pages (a drawer's): nowhere to go
        if panel_id == "bins":
            # The Bins panel takes the bin area with it, the open bins and the tools
            # (a layout with none: it moves alone).
            self.apply(L.move_area(layout, to))
            return
        self.apply(L.move(layout, panel_id, to))

    # Bins and tools apart (layout.bins_and_tools): the bin area and the tools over it.

    def reveal(self, w):
        """Every stack `w` is in shows the side holding it."""
        child, p = w, w.parentWidget()
        while p is not None:
            if isinstance(p, Stack) and p.currentWidget() is not child:
                p.setCurrentWidget(child)
            child, p = p, p.parentWidget()

    def bring_forward(self, h):
        """Panel host `h` in front in its group, and its side of any stack showing,
        without taking the focus."""
        _shells.revealing(self, h)  # in a face's drawer: the drawer out
        self.unfold_for(h)  # asked for while folded: open
        for st in self.stacks():  # in a closed bin column: the column open
            if st.isHidden() and st.isAncestorOf(h):
                self.open_bin_area(st)
        g = h.parentWidget()
        while g is not None and not isinstance(g, Group):
            g = g.parentWidget()
        if g is not None:
            g.setCurrentWidget(h)
        else:
            self.reveal(h)

    def stacks(self):
        """The bin areas in the windows, from those made (a search of every widget in the
        windows took 0.7 ms, and a tool's switch asks dozens of times)."""
        wins = set(self.windows)
        live = [st for st in self.made_stacks if shiboken6.isValid(st) and st.window() in wins]
        self.made_stacks[:] = [st for st in self.made_stacks if shiboken6.isValid(st)]  # those deleted go
        return live

    def tools_showing(self):
        """The stack whose tools are showing, or None."""
        return next((st for st in self.stacks() if st.currentIndex() == 1 and st.isVisible()), None)

    def show_bins(self, focus=True):
        """The bin area again, in place of the tools over it (Esc in a tool, or the Bins
        button on the tool strip)."""
        for st in self.stacks():
            st.setCurrentIndex(0)
            self.open_bin_area(st)
        if focus:
            g = next((g for st in self.stacks() for g in st.widget(0).findChildren(Group) + ([st.widget(0)] if isinstance(st.widget(0), Group) else [])
                      if any(g.widget(i).panel["kind"] == "bin" for i in range(g.count()))), None)
            h = g.currentWidget() if g is not None else self.widgets.get("bins")
            if h is not None:
                self.show_panel(h.panel["id"])

    def open_bin_area(self, st):
        """A closed bin area (a face's bin column) open again, at a usable width."""
        if not st.isHidden() or folded_node(st):  # folded to its strip is not closed
            return
        st.show()
        p = st.parentWidget()
        before, st.sizes_before = getattr(st, "sizes_before", None), None
        if before and before[0] == st.window().size():
            # As it was when it closed (the window the same size since): every divider back.
            for sp, sizes in before[1]:
                if shiboken6.isValid(sp) and len(sizes) == sp.count():
                    sp.setSizes(sizes)
            return
        if isinstance(p, QtWidgets.QSplitter):
            sizes, i = p.sizes(), p.indexOf(st)
            if sizes[i] < 200:
                take = max(int(self.theme.size("control_h")) * 12, sum(sizes) // 5)
                j = max((k for k in range(len(sizes)) if k != i), key=lambda k: sizes[k])
                sizes[j] = max(sizes[j] - take, 1)
                sizes[i] = take
                p.setSizes(sizes)
        self.tools_changed()

    def close_bin_areas(self):
        """The bin areas closed, where the face lets them (Flow's and Paper's column): what
        is beside them takes their width."""
        for st in self.stacks():
            if not st.isHidden():
                # Every divider of its window as it stands, to put back when it opens
                # again: what is beside it takes its width meanwhile, and gave it back
                # unevenly (Flow's canvas came back 500 px narrower, its monitors wider).
                st.sizes_before = (st.window().size(), [(sp, sp.sizes()) for sp in st.window().findChildren(QtWidgets.QSplitter)])
            st.hide()
        self.tools_changed()

    # Folding: a group of tabs folded to a strip where it is (maximize.PanelFold), what is
    # beside it taking its room; kept with the layout ("folded" on its panels' entries).

    def folds(self):
        """Every strip a folded group stands as, in the windows."""
        wins = set(self.windows)
        self.made_folds[:] = [f for f in self.made_folds if shiboken6.isValid(f) and f.parentWidget() is not None]
        return [f for f in self.made_folds if f.window() in wins]

    def fold_of(self, g):
        """The strip group `g` is folded to, or None."""
        return next((f for f in self.folds() if f.group is g), None) if g is not None else None

    def bins_strip(self):
        """The strip the Bins list is folded to, or None."""
        return self.fold_of(self.group_of("bins")) if "bins" in self.widgets else None

    def fold_place(self, g):
        """(the splitter, what stands for group `g` in it, why not) where `g` folds: the
        group, or the stack it is the showing side of (the tools over the bins, or the
        Bins list alone in one). It folds beside something showing that takes its room."""
        from editbrain_shell.maximize import FoldStrip
        if g is None or not g.count() or all(g.widget(i).panel["kind"] in BAR_KINDS for i in range(g.count())):
            return None, None, TX.tr("a bar of buttons doesn't fold")
        node = g
        st = g.parentWidget()
        if isinstance(st, Stack):
            if st.currentWidget() is not g:
                return None, None, TX.tr("it is not showing")
            node = st
        sp = node.parentWidget()
        if not isinstance(sp, Splitter):
            return None, None, TX.tr("nothing is beside it to take its room")
        beside = [x for x in (sp.widget(i) for i in range(sp.count())) if x is not node and showing(x)]
        if not beside and self.fold_outer(sp) is None:
            return None, None, TX.tr("nothing is left showing beside it to take its room")
        return sp, node, ""

    def fold_outer(self, sp):
        """Where the room goes when the last panel showing in split `sp` folds: (the split
        `sp` is in, `sp`'s part of it), if that split runs the same way and has something
        showing beside `sp`'s part (the bin area beside the monitors: folded whole, it is
        its strips side by side). None: `sp`'s last one stays."""
        part, up = sp, sp.parentWidget()
        while up is not None and not isinstance(up, (Splitter, Window)):
            part, up = up, up.parentWidget()
        if not isinstance(up, Splitter) or up.orientation() != sp.orientation():
            return None
        if not any(showing(x) for x in (up.widget(i) for i in range(up.count())) if x is not part):
            return None
        return up, part

    def fold_group(self, g, on, quiet=False):
        """Fold group `g` to a strip where it is, its panels' names along it, what is
        beside it taking its room (on), or open it again at the size it had. Playing,
        a fold that would resize a monitor is refused. True if it is folded after."""
        from editbrain_shell.maximize import FoldStrip, PanelFold
        strip = self.fold_of(g)
        if bool(on) == (strip is not None):
            return strip is not None
        if self.expanded is not None:  # a panel maximized: the window as it was first
            self.expand()
            if self.expanded is not None:
                return strip is not None
            strip = self.fold_of(g)
        sp = strip.parentWidget() if strip is not None else self.fold_place(g)[0]
        if sp is None:
            return False
        if self.playing and self.holds_monitor(sp):  # a monitor would be resized
            if not quiet:
                self.refused()
            return strip is not None
        hosts = [g.widget(i) for i in range(g.count())]
        # The dividers above keep their places: a splitter told its sizes when a part
        # was at its least width keeps the share it was told, and gives that back when
        # the fold lowers the least (the bin area shrank to its strip and bin).
        above, w = [], sp.parentWidget()
        while w is not None and not isinstance(w, Window):
            if isinstance(w, QtWidgets.QSplitter):
                above.append((w, w.sizes()))
            w = w.parentWidget()
        if on:
            _, node, _ = self.fold_place(g)
            focused = self.focused in {h.panel["id"] for h in hosts}
            sizes, i = sp.sizes(), sp.indexOf(node)
            strip = PanelFold(self, node, g, sizes[i], sum(sizes), sp.orientation() == QtCore.Qt.Orientation.Horizontal)
            self.made_folds.append(strip)
            side = strip.width() if strip.vertical else strip.height()
            # What takes its room: the next one showing, else the one before.
            shown = [k for k in range(sp.count()) if k != i and showing(sp.widget(k))]
            j = next((k for k in shown if k > i), shown[-1] if shown else None)
            node.hide()
            sp.insertWidget(i, strip)
            if j is not None:
                sizes[j] += sizes[i] - side  # (hidden, it has no divider, so the strip's is the one it had)
                sizes[i] = 0
                sizes.insert(i, side)
                sp.setSizes(sizes)
            else:
                # The last one showing in its split: the split closes to its strips, and
                # what is beside the split takes the room. How long the split was is
                # kept on it, for opening and for the layout.
                up, part = self.fold_outer(sp)
                held = next(h for w_, h in above if w_ is up)
                b = up.indexOf(part)
                strips = [k for k in range(sp.count()) if isinstance(sp.widget(k), FoldStrip) and not sp.widget(k).isHidden()]
                closed = side * len(strips) + sp.handleWidth() * max(len(strips) - 1, 0)
                # (as shares, not pixels: a layout folded again before its window has
                # settled opens to the same share, as a strip's own size does)
                sp.closed_from = (held[b], max(sum(held), 1), sum(sizes))
                part.closed_from = sp.closed_from  # (its part of the outer split, where that is a stack around it)
                near = [k for k in range(up.count()) if k != b and showing(up.widget(k))]
                n = next((k for k in near if k > b), near[-1])
                held[n] += held[b] - closed
                held[b] = closed
                sp.setSizes([side if k in strips else 0 for k in range(sp.count())])
            for h in hosts:
                h.panel["folded"] = True
            if focused:  # the keys go to a panel showing, not to one out of sight
                # (the last one showing in its split: to what took the split's room)
                near = sp.widget(j + 1 if j > i else j) if j is not None else up.widget(n)
                inside = [near] if isinstance(near, Group) else [x for x in near.findChildren(Group) if x.isVisible()]
                to = next((x.currentWidget() for x in inside if x.currentWidget() is not None and x.currentWidget().panel["kind"] not in BAR_KINDS), None)
                if to is not None:
                    self.show_panel(to.panel["id"])
        else:
            node = strip.hidden
            sizes, i = sp.sizes(), sp.indexOf(strip)
            side = sizes.pop(i)
            strip.hide()
            strip.setParent(None)
            strip.deleteLater()
            self.made_folds.remove(strip)
            for h in hosts:
                h.panel.pop("folded", None)
            node.show()
            i = sp.indexOf(node)
            others = [k for k in range(len(sizes)) if k != i and not sp.widget(k).isHidden() and not isinstance(sp.widget(k), PanelFold)]
            if others:
                j = max(others, key=lambda k: sizes[k])
                room = sizes[j] + side
                want = min(strip.open_size(sum(sizes) + side), max(room - Splitter.MIN, side))
                sizes[j] = room - want
                sizes[i] = want
                sp.setSizes(sizes)
            elif getattr(sp, "closed_from", None) is not None:
                # Its split was closed to its strips: the split as long as it was again,
                # the room back from the biggest beside it, this panel all of it but the
                # strips still folded.
                (long, of, _), sp.closed_from = sp.closed_from, None
                outer = self.fold_outer(sp)
                if outer is not None:
                    up, part = outer
                    part.closed_from = None
                    held = next(h for w_, h in above if w_ is up)
                    b = up.indexOf(part)
                    was = int(round(long * sum(held) / of))
                    near = [k for k in range(up.count()) if k != b and showing(up.widget(k))]
                    n = max(near, key=lambda k: held[k])
                    grow = max(min(was - held[b], held[n] - Splitter.MIN), 0)
                    held[n] -= grow
                    held[b] += grow
                    sizes[i] = max(held[b] - sum(sizes[k] for k in range(len(sizes)) if k != i), side)
                    sp.setSizes(sizes)
        for up, held in above:  # the dividers around it as they were: its room came from beside it
            up.setSizes(held)
        self.changed()
        return bool(on)

    def fold_bins(self, on):
        """The Bins list folded (or open again): Shell.fold_group of its group."""
        return self.fold_group(self.group_of("bins"), on) if "bins" in self.widgets else False

    def open_fold(self, strip, panel_id=None):
        """A folded group's strip clicked: the group open again, the panel whose name
        was clicked showing."""
        if strip not in self.folds():
            return
        g = strip.group
        if not self.fold_group(g, False) and panel_id in self.widgets and g.indexOf(self.widgets[panel_id]) >= 0:
            g.setCurrentWidget(self.widgets[panel_id])

    def unfold_for(self, h, quiet=True):
        """Panel host `h` asked for: what it is folded in opens (its own group, or a
        stack folded around it)."""
        for f in self.folds():
            if f.group.indexOf(h) >= 0 or f.hidden.isAncestorOf(h):
                self.fold_group(f.group, False, quiet=quiet)

    def tidy_folds(self):
        """After panels close where they are: a strip whose group went goes too, and one
        left with nothing showing beside it opens again."""
        for f in self.folds():
            sp = f.parentWidget()
            if not shiboken6.isValid(f.group) or not shiboken6.isValid(f.hidden) or f.hidden.parentWidget() is not sp or not f.group.count():
                self.made_folds.remove(f)
                f.hide()
                f.setParent(None)
                f.deleteLater()
            elif not any(showing(sp.widget(i)) for i in range(sp.count())) and getattr(sp, "closed_from", None) is None:
                self.fold_group(f.group, False)  # (a split closed to its strips on purpose stays closed)

    def refold(self):
        """A layout built: its folded groups folded again, where they still can be (else
        they stay open, and are kept so)."""
        seen = []
        for h in list(self.widgets.values()):
            if h.panel.get("folded"):
                g = self.group_of(h.panel["id"])
                if g is not None and g not in seen:
                    seen.append(g)
        for g in seen:
            for i in range(g.count()):
                g.widget(i).panel.pop("folded", None)
        for g in seen:
            if self.fold_place(g)[0] is not None:
                self.fold_group(g, True)

    def tools_changed(self):
        for f in self.folds():
            if isinstance(f.hidden, Stack) and f.hidden.currentWidget() is not f.group:
                self.fold_group(f.group, False, quiet=True)  # its other side asked for (a tool over the folded list): open, to show it
        self.changed()
        for w in self.windows:
            strip = getattr(w, "tool_strip", None)
            if strip is not None:
                strip.refresh()

    def bin_area_of(self, group):
        """The bin area `group` is in (the widget holding the Bins panel's tree and the
        open bins beside it), or None if it holds neither."""
        kinds = {group.widget(i).panel["kind"] for i in range(group.count())}
        if not kinds & set(L.BIN_KINDS):
            return None
        p = group.parentWidget()
        if isinstance(p, Splitter) and all(group_kinds(g) <= set(L.BIN_KINDS) for g in p.findChildren(Group)):
            return p
        return group

    def replace_widget(self, old, new):
        """`new` in `old`'s place, at its size; `old` loose, to be put inside it."""
        parent = old.parentWidget()
        if isinstance(parent, QtWidgets.QSplitter):
            # insertWidget, not replaceWidget: PySide leaves a widget put in by
            # replaceWidget owned by Python, so a splitter made here was freed, with
            # everything in it, once the caller returned (a bin opened beside a tree
            # sharing its group lost both groups).
            sizes, i = parent.sizes(), parent.indexOf(old)
            parent.insertWidget(i, new)
            old.setParent(None)
            parent.setSizes(sizes)
        elif isinstance(parent.layout(), QtWidgets.QBoxLayout) and parent.layout().indexOf(old) >= 0:
            # A box a face holds panels in (Modern's drawers): the same place and stretch.
            box = parent.layout()
            i = box.indexOf(old)
            stretch = box.stretch(i)
            box.insertWidget(i, new, stretch)
            box.removeWidget(old)
            old.setParent(None)
        else:  # a stack: the window's pages, or the bin area and tools
            i, shown = parent.indexOf(old), parent.currentWidget() is old
            parent.insertWidget(i, new)
            parent.removeWidget(old)
            if shown:
                parent.setCurrentWidget(new)

    def tools_group(self, near):
        """The group for tools over the bin area `near` is in: the stack's, else one made
        now, in place."""
        area = self.bin_area_of(near)
        st = area.parentWidget() if area is not None else None
        if isinstance(st, Stack):
            groups = st.tool_groups()
            if groups:
                return groups[0]
            g = Group(self)  # the bins' stack with no tools yet: their group made in it
            g.tools = True
            st.addWidget(g)
            return g
        st = Stack(self)
        self.replace_widget(area, st)
        st.addWidget(area)
        g = Group(self)
        g.tools = True
        st.addWidget(g)
        area.show()
        return g

    def open_beside(self, panel, near_id, share=0.45):
        """Show a panel in a group of its own split off beside `near_id`'s, on its right
        with `share` of the width (else as open_panel puts it), so both are seen: the
        Edit list beside the Transcript panel. In place, as open_panel."""
        near = self.widgets.get(near_id)
        if panel["id"] in self.widgets or near is None:
            return self.open_panel(panel, next_to=near_id)
        group = near.parentWidget()
        while group is not None and not isinstance(group, Group):
            group = group.parentWidget()
        if group is None:
            return self.open_panel(panel, next_to=near_id)
        width = group.width()
        g = Group(self)
        g.tools = getattr(group, "tools", False)
        parent = group.parentWidget()
        if isinstance(parent, Splitter) and parent.orientation() == QtCore.Qt.Orientation.Horizontal:
            sizes = parent.sizes()
            i = parent.indexOf(group)
            parent.insertWidget(i + 1, g)
            take = round(sizes[i] * share)
            parent.setSizes(sizes[:i] + [sizes[i] - take, take] + sizes[i + 1:])
        else:
            sp = Splitter(QtCore.Qt.Orientation.Horizontal)
            sp.setHandleWidth(self.theme.size("divider"))
            sp.setChildrenCollapsible(False)
            sp.splitterMoved.connect(lambda *_: self.changed())
            self.replace_widget(group, sp)
            sp.addWidget(group)
            sp.addWidget(g)
            group.show()
            take = round(width * share)
            sp.setSizes([max(width - take, 1), max(take, 1)])
        h = panels.Host(self, dict(panel, args=dict(panel.get("args", {}))))
        self.widgets[panel["id"]] = h
        g.addTab(h, L.shown(panel))
        self.changed()
        return h

    def bins_group(self, near):
        """The group for a bin opened from the Bins panel's tree (in `near`): the open bins'
        own, else one made now beside the tree, in place."""
        area = self.bin_area_of(near)
        if area is None:
            return near
        here = [area] if isinstance(area, Group) else area.findChildren(Group)
        g = next((g for g in here if "bin" in group_kinds(g)), None)
        if g is not None:
            return g
        tree = next((g for g in here if "bins" in group_kinds(g)), near)
        g = Group(self)
        width = tree.width()
        if isinstance(area, Splitter) and area.orientation() == QtCore.Qt.Orientation.Horizontal:
            area.insertWidget(area.indexOf(tree) + 1, g)
            sizes = area.sizes()
        else:
            s = Splitter(QtCore.Qt.Orientation.Horizontal)
            s.setHandleWidth(self.theme.size("divider"))
            s.setChildrenCollapsible(False)
            s.splitterMoved.connect(lambda *_: self.changed())
            self.replace_widget(tree, s)
            s.addWidget(tree)
            s.addWidget(g)
            tree.show()
            area = s
        sizes = area.sizes()
        i = area.indexOf(tree)
        share = min(220, max(width // 4, 120))
        sizes[i + 1] = max(width - share, 1)
        sizes[i] = share
        area.setSizes(sizes)
        return g

    def open_panel(self, panel, next_to=None):
        """Show a panel ({"id", "kind", "title", "args"}) as a tab of `next_to`'s group (else
        the first window's current page's first group), or bring it forward if it is open.
        Added in place, not by building the layout again, so nothing else moves and the
        monitors keep their picture (even while playing)."""
        h = self.widgets.get(panel["id"]) or _shells.opening(self, panel)  # a face may hold it its own way
        if h is None:
            near = self.widgets.get(next_to)
            group = near.parentWidget() if near is not None else None
            while group is not None and not isinstance(group, Group):
                group = group.parentWidget()
            if group is None:
                win = self.windows[0]
                group = win.stack.currentWidget().findChildren(Group)[0] if not isinstance(win.stack.currentWidget(), Group) else win.stack.currentWidget()
            # Bins and tools apart: anything but a bin opened beside the bins goes over
            # them, with the tools; a bin among the open bins; a panel used with the bins
            # (the Page) beside the bin area, both showing.
            if panel["kind"] in L.BESIDE_KINDS and (self.bin_area_of(group) is not None or getattr(group, "tools", False)):
                self.apply(L.beside_bin_area(self.snapshot(), [dict(panel, args=dict(panel.get("args", {})))]), wait=True)
                h = self.widgets.get(panel["id"])
                if h is None:
                    return None  # (playing: it opens when play stops)
            elif panel["kind"] not in L.BIN_KINDS and self.bin_area_of(group) is not None:
                group = self.tools_group(group)
            elif panel["kind"] in ("bin", "project_media"):
                group = self.bins_group(group)
            if h is None:
                h = panels.Host(self, dict(panel, args=dict(panel.get("args", {}))))
                self.widgets[panel["id"]] = h
                group.addTab(h, L.shown(panel))
                self.changed()
        group = h.parentWidget()
        while group is not None and not isinstance(group, Group):
            group = group.parentWidget()
        if group is not None:
            group.setCurrentWidget(h)
        self.focus(panel["id"])
        return h

    def to_page(self, panel_id, window, page):
        self.apply(L.move_to_page(self.snapshot(), panel_id, window, page))

    def drag(self, panel_id, source):
        d = QtGui.QDrag(source)
        m = QtCore.QMimeData()
        m.setData(MIME, panel_id.encode())
        d.setMimeData(m)
        w = self.widgets[panel_id]
        size = w.size()
        A = QtCore.Qt.DropAction
        d.setDragCursor(grip(), A.MoveAction)
        d.setDragCursor(grip(blocked=True), A.CopyAction)  # over a window, where nothing lands
        d.setDragCursor(grip(new_window=True), A.IgnoreAction)  # off every window
        result = d.exec(A.MoveAction | A.CopyAction)
        self.hide_marks()
        if result == A.IgnoreAction:
            pos = QtGui.QCursor.pos()
            if QtWidgets.QApplication.widgetAt(pos) is None:  # dropped off every window
                self.to_window(panel_id, pos, size)

    def hide_marks(self):
        self.area.hide()
        self.caret.hide()
        self.guides.hide()

    def to_window(self, panel_id, pos=None, size=None):
        pos = pos or QtGui.QCursor.pos()
        screen = QtGui.QGuiApplication.screenAt(pos) or QtGui.QGuiApplication.primaryScreen()
        g = screen.geometry()
        size = size or QtCore.QSize(960, 600)
        geometry = [round(v * screen.devicePixelRatio()) for v in (pos.x() - g.x() - 40, pos.y() - g.y() - 15, max(size.width(), 480), max(size.height(), 300))]
        self.move(panel_id, {"window": "new", "screen": screen.name(), "geometry": geometry})

    def panel_commands(self, menu, kind, skip=(), panel=None, rest=True):
        """The commands of a panel kind into `menu`, each with its key (filled as the menu
        opens, so a panel kind loaded or changed since shows as it is now), run on `panel`
        (else the focused one); the names. `rest` False: only what the kind's own grouping
        names (the menu bar's Timeline menu; its tab's Timeline commands has them all)."""
        k = registry.panels.get(kind)
        names = [pa.name for pa in (k.actions if k else []) if pa.name in A.ACTIONS and pa.name not in skip]

        checked = getattr(k.cls, "menu_checked", None) if k else None

        def add(m, name, title=None):
            key = self.key_text(name)
            title = TX.tr(title) if title else A.ACTIONS[name].title
            a = m.addAction(f"{title}\t{key}" if key else title, lambda name=name: A.run(A.Context(self, panel or self.focused_panel()), name))
            a.setData(name)  # F1 on it: its help
            on = checked(self, name) if checked else None
            if on is None and name in CHOSEN:  # one of the shell's own choices, named by the kind's groups
                on = bool(CHOSEN[name](self))
            if on is not None:  # a tick box: a tool chosen, a setting on
                a.setCheckable(True)
                a.setChecked(on)
            if title != A.ACTIONS[name].title:
                a.setToolTip(A.ACTIONS[name].title)
        # A kind's own grouping (its class's `menu_groups`: [(submenu title, "a/b" for one
        # inside another, or None for the menu itself, [name or (name, short title), None
        # for a line])], and `menu_more`, the same, for the full list only); a command they
        # leave out goes last.
        placed, subs = set(), {}
        groups = list(getattr(k.cls, "menu_groups", None) or []) if k else []
        if rest and k:  # the full list keeps its grouping for what the bar's menu leaves out
            groups += list(getattr(k.cls, "menu_more", None) or [])
        for group, entries in groups:
            entries = [e if e is None else (e, None) if isinstance(e, str) else e for e in entries]
            # (The kind's own commands, and any other command its groups name: the
            # timeline's Trim group has Trim mode, which is no panel's. None is a line.)
            entries = [e for e in entries if e is None or e[0] in names
                       or (e[0] in A.ACTIONS and e[0] not in skip and not any(e[0] == pa.name for pa in k.actions))]
            while entries and entries[-1] is None:
                entries.pop()
            if not any(entries):
                if group is None and not rest:
                    menu.addSeparator()  # (None, []): a line in the bar's menu
                continue
            if group is None:
                menu.addSeparator()
                sub = menu
            else:
                sub, path = menu, ""
                for part in group.split("/"):
                    path += "/" + part
                    if path not in subs:
                        subs[path] = sub.addMenu(TX.tr(part))
                    sub = subs[path]
            sub.setToolTipsVisible(True)
            for e in entries:
                if e is None:
                    sub.addSeparator()
                else:
                    add(sub, e[0], e[1])
                    placed.add(e[0])
        rest = sorted((n for n in names if n not in placed), key=lambda n: A.ACTIONS[n].title.lower()) if rest else []
        if rest and placed:
            menu.addSeparator()
        for name in rest:
            add(menu, name)
        menu.setToolTipsVisible(True)
        return names + sorted(placed - set(names))  # (with the other commands its groups named)

    def _commands_on_show(self, menu, kind, skip=(), rest=True):
        menu.aboutToShow.connect(lambda: (menu.clear(), self.panel_commands(menu, kind, skip, rest=rest),
                                          menu.isEmpty() and menu.addAction(TX.trc("no commands", "None")).setEnabled(False)))

    def panel_under_pointer(self):
        """The panel the mouse is over, else the focused one: its id, or None."""
        w = QtWidgets.QApplication.widgetAt(QtGui.QCursor.pos())
        hosts = {id(h): pid for pid, h in self.widgets.items()}
        while w is not None:
            if id(w) in hosts:
                return hosts[id(w)]
            w = w.parentWidget()
        p = self.focused_panel()
        return p["id"] if p else None

    def expand(self, panel_id=None):
        """Maximize a panel (the one under the mouse, else the focused one): it fills its
        window, every other part folded into a strip where it was, its panels' names on
        it (maximize.py); maximized already, put the window back as it was. Playing,
        refused if a monitor would be resized or hidden."""
        if self.expanded is not None:
            if self.playing and self.holds_monitor(self.expanded[0][0].window()):
                self.refused()
                return
            for sp, ws, strips in self.expanded:
                for st in strips:
                    st.hide()
                    st.setParent(None)
                    st.deleteLater()
                for w in ws:
                    w.show()
                sp.setSizes(sp.kept_sizes)
                del sp.kept_sizes
            self.expanded = None
            self.changed()
            return
        from editbrain_shell.maximize import FoldStrip, PanelFold
        panel_id = panel_id or self.panel_under_pointer()
        host = self.widgets.get(panel_id)
        if host is None:
            return
        self.unfold_for(host, quiet=False)  # a folded panel maximized: open first
        if host.panel.get("folded"):
            return
        hidden = []
        w = host
        while w is not None and not isinstance(w, Window):
            up = w.parentWidget()
            if isinstance(up, QtWidgets.QSplitter):
                # The Bins list folded stays so: neither it nor its strip is folded again.
                hidden.append((up, [up.widget(i) for i in range(up.count()) if up.widget(i) is not w and not up.widget(i).isHidden()
                                    and not isinstance(up.widget(i), PanelFold)]))
            w = up
        if not any(ws for _, ws in hidden):
            return
        # Playing, a monitor hidden or one made bigger would be resized: refused.
        if self.playing and self.holds_monitor(host.window()):
            self.refused()
            return
        folded = []
        for sp, ws in hidden:
            sp.kept_sizes = sp.sizes()
            total = sum(sp.kept_sizes)
            strips = []
            for x in ws:
                i = sp.indexOf(x)
                x.hide()
                st = FoldStrip(self, x, vertical=sp.orientation() == QtCore.Qt.Orientation.Horizontal)
                sp.insertWidget(i, st)
                strips.append(st)
            # The strips at their thickness, the rest to the part holding the panel.
            side = int(self.theme.size("header_h"))
            sp.setSizes([0 if sp.widget(k).isHidden() else side if isinstance(sp.widget(k), FoldStrip) else total for k in range(sp.count())])
            folded.append((sp, ws, strips))
        self.expanded = folded

    def maximize_to(self, panel_id):
        """Another panel fills the window instead (a strip's name clicked)."""
        if self.expanded is not None:
            self.expand()
        if self.expanded is None:
            self.expand(panel_id)

    def holds_monitor(self, w):
        """Whether a monitor's panel is in widget w."""
        return any(r in self.widgets and (self.widgets[r] is w or w.isAncestorOf(self.widgets[r])) for r in ("source", "record"))

    def panel_menu(self, panel_id, at):
        panel = self.widgets[panel_id].panel if panel_id in self.widgets else None
        kind = panel["kind"] if panel else ""
        mm = menus.Menu(A.Context(self, panel), "panel.tab", help=f"panel/{kind}" if kind in registry.panels else None, thing={"panel": panel_id})
        self.panel_entries(mm, panel_id, at, commands=True)
        mm.exec(at)

    def panel_entries(self, mm, panel_id, at, commands=False):
        """Into menus.Menu `mm`: what a panel's tab offers (Maximize, its commands, Text
        size, Move to…, Close): its tab's right-click, and "This panel" at the end of a
        panel's own menu (menus.Menu own=True)."""
        panel = self.widgets[panel_id].panel if panel_id in self.widgets else None
        kind = panel["kind"] if panel else ""
        m = mm.q
        mm.command("shell.expand_panel", TX.tr("Put back as it was") if self.expanded is not None else TX.tr("Maximize (the rest fold to strips)"), panel=panel_id)
        if kind not in BAR_KINDS and panel_id in self.widgets:
            mm.command("shell.fold_panel", TX.tr("Fold to a strip"), why=self.fold_place(self.group_of(panel_id))[2] or None, panel=panel_id, folded=True)
        m.addSeparator()
        if commands and kind in registry.panels and registry.panels[kind].actions:
            self.panel_commands(m.addMenu(TX.tr("{panel} commands", panel=registry.panels[kind].shown)), kind, panel=panel)
            m.addSeparator()
        if panel is not None and kind not in BAR_KINDS:
            text = mm.sub(TX.tr("Text size"))
            text.command("shell.text_larger", TX.tr("Larger"))
            text.command("shell.text_smaller", TX.tr("Smaller"))
            text.command("shell.text_normal", TX.tr("The usual size"))
            m.addSeparator()
        self.move_entries(m, panel_id, at)
        m.addSeparator()
        m.addAction(TX.tr("Close"), lambda: self.close_bins([panel_id]) if kind == "bin" else self.close_in_place([panel_id]))
        if kind == "bin":
            mm.command("bins.close_all", TX.tr("Close all bins"))

    def move_entries(self, m, panel_id, at):
        """Into QMenu `m`: where panel `panel_id` can be moved (a new page, a new window,
        another page, another window): the tab's right-click, and a bar's, which has no
        tab to drag."""
        found = L.find(self.snapshot(), panel_id)
        if found is None:
            return
        m.addAction(TX.tr("Move to a new page"), lambda: self.move(panel_id, {"page": found[0], "at": found[1] + 1}))
        m.addAction(TX.tr("Move to a new window"), lambda: self.to_window(panel_id, at))
        pages = m.addMenu(TX.tr("Move to page"))
        for wi, w in enumerate(self.windows):
            for pi in range(w.pages.count()):
                if (wi, pi) != found[:2]:
                    name = w.pages.tabText(pi) if len(self.windows) == 1 else TX.tr("Window {n}: {page}", n=wi + 1, page=w.pages.tabText(pi))
                    pages.addAction(name, lambda wi=wi, pi=pi: self.to_page(panel_id, wi, pi))
        pages.setEnabled(not pages.isEmpty())
        for i, w in enumerate(self.windows):
            if i != found[0]:
                m.addAction(TX.tr("Move to window {n} as a page", n=i + 1), lambda i=i: self.move(panel_id, {"page": i}))

    def page_menu(self, window, page, at):
        mm = menus.Menu(A.Context(self, self.focused_panel()), "page.tab", help="task/layouts-and-keys", thing={"window": window, "page": page})
        m = mm.q
        snap = self.snapshot()
        if len(snap["windows"][window]["pages"]) > 1 or window != 0:
            pos = at
            screen = QtGui.QGuiApplication.screenAt(pos) or QtGui.QGuiApplication.primaryScreen()
            g = screen.geometry()
            m.addAction(TX.tr("Move to a new window"), lambda: self.apply(
                L.move_page(snap, window, page, geometry=[round(v * screen.devicePixelRatio()) for v in (pos.x() - g.x(), pos.y() - g.y(), 960, 600)],
                            screen=screen.name())))
        for i in range(len(self.windows)):
            if i != window:
                m.addAction(TX.tr("Move to window {n}", n=i + 1), lambda i=i: self.apply(L.move_page(snap, window, page, to_window=i)))
        m.addAction(TX.tr("Rename…"), lambda: self.rename_page(window, page))
        m.addSeparator()
        mm.command("shell.save_layout_as")
        mm.command("shell.default_layout")
        mm.exec(at)

    def rename_page(self, window, page):
        w = self.windows[window]
        name, ok = QtWidgets.QInputDialog.getText(w, TX.tr("Rename page"), TX.tr("Name:"), text=w.pages.tabText(page))
        if ok:
            w.titles[page] = name
            w.pages.setTabText(page, name or L.page_title({"root": snapshot(w.stack.widget(page))}))
            self.changed()

    # Named layouts.

    def menus(self, window):
        """The menu bar: what an editor would look for there, grouped by what it acts on in
        the order of the work (the project, the bin, the clip, marks, playing, the
        sequence, the timeline, effects), each command in one place, a submenu no deeper
        than one below its menu. A command that is not here has its home in
        actions.NOT_IN_BAR; help_check holds the bar to its shape. Each menu is a list
        (menu_list): a command's name, (name, short title), (name, short title, args),
        None for a line, or (submenu title, [...]); an entry is short where its menu
        already says what it acts on, its full title on hover."""
        from .tool_strip import TOOLS as STRIP_TOOLS
        bar = window.menuBar()
        sort_by = [("name", TX.tr_later("Name")), ("start", TX.tr_later("Start")), ("duration", TX.tr_later("Duration")), ("created", TX.tr_later("Made")), ("color", TX.tr_later("Color")), ("reel", TX.tr_later("Reel"))]
        self.menu_list(bar.addMenu(TX.tr("&File")), [
            "project.window", "project.new", "project.open", (TX.tr_later("Open recent"), []), "project.close", None,
            ("project.save", TX.tr_later("Save now")), "project.save_as", "project.people",
            (TX.tr_later("Copy project"), [("project.rename", TX.tr_later("Rename it…")), None, ("project.copy_with_media", TX.tr_later("With its media…")), ("project.copy_without_media", TX.tr_later("Without media…")), None,
                              ("project.duplicate", TX.tr_later("Duplicate beside it…")), None, ("project.bring_back", TX.tr_later("Bring a travel copy back…"))]), None,
            (TX.tr_later("Import"), [("media.ingest", TX.tr_later("Media…")), None,
                        ("window.interchange", TX.tr_later("Cut (OTIO, EDL, XML, AAF)…")), ("avid.convert", TX.tr_later("Avid project…")), None,
                        ("script.bring_in", TX.tr_later("Script (PDF, Final Draft, Fountain)…")), ("captions.import", TX.tr_later("Captions…")), ("titler.import_file", TX.tr_later("Title file…"))]),
            (TX.tr_later("Export"), [("frames.export_frame", TX.tr_later("Frame…")), ("frames.export_marked", TX.tr_later("Marked frames…")), None,
                        ("window.interchange", TX.tr_later("Cut (OTIO, EDL, XML, AAF, ALE)…")), ("captions.export", TX.tr_later("Captions…"))]),
            "output.window", ("output.render_again", TX.tr_later("Render again as last time")), None,
            ("media_tool.open", TX.tr_later("Media tool…")), None,
            (TX.tr_later("Trash"), [("project.trash", TX.tr_later("Move project to the Trash…")), ("project.trash_with_media", TX.tr_later("Delete project with its media…"))]),
            None,
            "shell.quit"])
        self.menu_list(bar.addMenu(TX.tr("&Edit")), [
            "editbrain.undo", "editbrain.redo", None,
            "editbrain.splice_in", "editbrain.overwrite", "editbrain.sync_point_overwrite", "editbrain.fit_to_fill", None,
            "editbrain.lift", "editbrain.extract", None,
            "editbrain.add_edit", ("editbrain.join_edit", TX.tr_later("Join the through edit")), None,
            "inspector.copy_settings", "inspector.paste_settings", "inspector.paste_settings_choose", None,
            "shell.settings",
            (TX.tr_later("Keymap"), [("shell.keyboard", TX.tr_later("Keymap editor…")), None,
                        "shell.keys_avid", "shell.keys_premiere", "shell.keys_resolve", None,
                        ("shell.save_keymap_as", TX.tr_later("Save keymap as…")), (TX.tr_later("Saved keymaps"), []),
                        ("shell.default_keymap", TX.tr_later("Put every key back")), None,
                        "shell.export_keymap", "shell.import_keymap"]),
            (TX.tr_later("Buttons and icons"), [("shell.buttons", TX.tr_later("Buttons…")), ("shell.icons", TX.tr_later("Icons…"))])])
        new = [("media.new_colour", TX.tr_later("Color…"))] + [(n, t) for _, n, t in _generated.KINDS_MADE] + [None, ("particles.new", TX.tr_later("Particles…"))]
        self.menu_list(bar.addMenu(TX.tr("&Bin")), [
            ("bins.new_bin", TX.tr_later("New bin")), ("bins.new_folder", TX.tr_later("New folder")),
            (TX.tr_later("New"), new),
            (TX.tr_later("New, cut in"), [(f"{n}_cut_in", t) for _, n, t in _generated.KINDS_MADE]),
            ("bin.ingest", TX.tr_later("Ingest files into the bin…")), ("bin.project_media", TX.tr_later("Project media")),
            None,
            (TX.tr_later("View"), [("bin.show_list", TX.tr_later("As a list")), ("bin.show_frames", TX.tr_later("As frames")), ("bin.toggle_map", TX.tr_later("Bin map")), None,
                      ("bins.show_all", TX.tr_later("Show all bins")), ("bins.hide_not_mine", TX.tr_later("Hide bins I didn't make")), None,
                      ("shell.fold_bins", TX.tr_later("Fold the Bins list"))]),
            (TX.tr_later("Sort"), [("bin.tidy", t, {"by": k}) for k, t in sort_by] + [None, ("bin.tidy", TX.tr_later("Tidy in the present order"))]),
            (TX.tr_later("Arrange"), [("bin.arrange_row", TX.tr_later("In a row")), ("bin.arrange_column", TX.tr_later("In a column")), ("bin.arrange_grid", TX.tr_later("As a grid")), None,
                         ("bin.straighten", TX.tr_later("Straighten")), ("bin.arrange_back", TX.tr_later("Put back as they were"))]),
            (TX.tr_later("Stack"), [("bin.stack", TX.tr_later("Stack the chosen")), ("bin.unstack", TX.tr_later("Unstack")), ("bin.stack_top", TX.tr_later("Put on top")),
                       ("bin.billboard", TX.tr_later("Billboard…")), ("bin.remove_billboard", TX.tr_later("Remove billboard")), None,
                       ("bin.next_take", TX.tr_later("Next take")), ("bin.previous_take", TX.tr_later("Previous take"))]),
            None,
            ("bin.storyboard_splice", TX.tr_later("Splice in, in storyboard order")), ("bin.storyboard_overwrite", TX.tr_later("Overwrite, in storyboard order")),
            None,
            (TX.tr_later("Find footage"), [("characters.search", TX.tr_later("By character…")), ("performances.find_marked", TX.tr_later("Performances of the marked words"))]),
            (TX.tr_later("Sharing"), [("sharing.open_for_editing", TX.tr_later("Open for editing")), ("sharing.ask", TX.tr_later("Ask for it")), ("sharing.take_over", TX.tr_later("Take over…")),
                         ("sharing.duplicate_mine", TX.tr_later("Duplicate into a bin of mine…"))]),
            None,
            ("bins.close_all", TX.tr_later("Close all bins"))])
        # The chosen clip, in a bin or in the timeline.
        self.menu_list(bar.addMenu(TX.tr("C&lip")), [
            ("bin.subclip", TX.tr_later("Subclip from the marks")), ("bin.add_note", TX.tr_later("Add a note")), ("bin.thumbnail_to_in", TX.tr_later("Set the bin frame to the mark in")), None,
            ("clip.gain", TX.tr_later("Gain…")),
            (TX.tr_later("Channels"), [(n, t) for _, n, t in _channels.LAYOUTS]),
            ("clip.sound_tracks", TX.tr_later("Sound tracks that play…")),
            (TX.tr_later("Input color"), [("clip.colour", TX.tr_later("Input color…")), None,
                             ("clip.camera_luts_auto", TX.tr_later("Camera LUTs back to Automatic…")), ("clip.no_named_colour", TX.tr_later("Clips with no named color…"))]),
            (TX.tr_later("Alpha"), [("clip.alpha_straight", TX.tr_later("Straight")), ("clip.alpha_premultiplied", TX.tr_later("Premultiplied")),
                       ("clip.alpha_ignore", TX.tr_later("Ignore")), ("clip.alpha_invert", TX.tr_later("Invert"))]),
            None,
            (TX.tr_later("Speed"), [("speed.box", TX.tr_later("Speed…")), ("speed.freeze_frame", TX.tr_later("Freeze frame…")), None, ("speed.backwards", TX.tr_later("Backwards")),
                       ("speed.every_frame", TX.tr_later("Play every frame (slow motion)")), ("speed.add_key", TX.tr_later("Add a speed keyframe at the playhead")), None,
                       ("speed.normal", TX.tr_later("Remove speed effect"))]),
            ("timeline.off_on", TX.tr_later("Turn off or on")), ("timeline.only_this", TX.tr_later("Only this one on")),
            (TX.tr_later("Shot"), [("shot.send_nuke", TX.tr_later("Send to Nuke")), ("shot.send_fusion", TX.tr_later("Send to Fusion")), ("shot.send_resolve", TX.tr_later("Send to Resolve")), ("shot.send_plate", TX.tr_later("Send the plate alone")), None,
                      ("shot.take", TX.tr_later("Take the result")), None,
                      ("shot.play_original", TX.tr_later("Play the original")), ("shot.play_newest", TX.tr_later("Play the newest version")), None,
                      ("shot.say", TX.tr_later("Say which shots are out")), None, ("shot.open_script", TX.tr_later("Open the version's script")), ("shot.keep_script", TX.tr_later("Keep the saved script with this version"))]),
            None,
            (TX.tr_later("Sync"), [("sync.by_waveform", TX.tr_later("By waveform")), ("sync.by_timecode", TX.tr_later("By timecode")), ("sync.by_marks", TX.tr_later("By marks")), ("sync.mode", TX.tr_later("Sync mode")),
                      ("sync.clips", TX.tr_later("Sync panel…")), None,
                      ("timeline.move_into_sync", TX.tr_later("Move into sync")), ("timeline.slip_into_sync", TX.tr_later("Slip into sync"))]),
            (TX.tr_later("Multicam"), _multicam.MAKE_MENU),
            (TX.tr_later("Transcript and faces"), [("media.transcribe", TX.tr_later("Transcribe…")), ("media.find_speakers", TX.tr_later("Find speakers…")), ("media.find_faces", TX.tr_later("Find faces…")), None,
                                      ("media.transcribe_not_done", TX.tr_later("Transcribe all not done")), ("media.find_faces_not_done", TX.tr_later("Find faces in all not done")),
                                      ("people.find_all", TX.tr_later("Find faces in every take")), None,
                                      ("media.cancel_transcribe", TX.tr_later("Cancel transcribing")), ("media.delete_transcript", TX.tr_later("Delete transcript…"))]),
            (TX.tr_later("Media"), [("media.move_to_library", TX.tr_later("Move to another library…")), ("media.trash", TX.tr_later("Move media to the Trash…")), None,
                       ("media.say_where", TX.tr_later("Say where media is…")), ("media.check_files", TX.tr_later("Check files"))])])
        self.menu_list(bar.addMenu(TX.tr("&Mark")), [
            "editbrain.mark_in", "editbrain.mark_out", "editbrain.clear_in", "editbrain.clear_out", "editbrain.clear_marks", None,
            (TX.tr_later("Go to"), [("editbrain.go_to_in", TX.tr_later("In")), ("editbrain.go_to_out", TX.tr_later("Out")), None,
                       ("editbrain.previous_edit", TX.tr_later("Previous edit")), ("editbrain.next_edit", TX.tr_later("Next edit")),
                       ("editbrain.edits_every_track", TX.tr_later("Edits on every track")), None,
                       ("editbrain.go_to_start", TX.tr_later("Start")), ("editbrain.go_to_end", TX.tr_later("End")), None,
                       ("editbrain.type_timecode", TX.tr_later("Timecode…"))]),
            None,
            "editbrain.match_frame", "editbrain.reverse_match_frame", ("editbrain.find_bin", TX.tr_later("Find the clip's bin")), None,
            ("marker.add", TX.tr_later("Add marker")), ("marker.add_sequence", TX.tr_later("Add sequence marker")), ("marker.add_note", TX.tr_later("Add marker and type its note")),
            ("marker.previous", TX.tr_later("Previous marker")), ("marker.next", TX.tr_later("Next marker")), None,
            (TX.tr_later("Relative sync"), [("marker.set_boss", TX.tr_later("Set Boss")), ("marker.set_worker", TX.tr_later("Set Worker")),
                               ("marker.clear_boss", TX.tr_later("Clear the waiting Boss")), ("marker.break_pair", TX.tr_later("Break the pair"))])])
        proxies = [n for n, _, _ in _proxies.MODES] + [None, "playback.make_missing_proxies"]
        self.menu_list(bar.addMenu(TX.tr("&Play")), [
            "editbrain.play_stop", "editbrain.shuttle_back", "editbrain.stop", "editbrain.shuttle_forward", None,
            ("editbrain.step_back", TX.tr_later("Back a frame")), ("editbrain.step_forward", TX.tr_later("Forward a frame")), None,
            "editbrain.gang", ("shell.screening", TX.tr_later("Full-screen playback")), None,
            (TX.tr_later("Proxies"), proxies)])
        seq = bar.addMenu(TX.tr("Se&quence"))  # Alt+S is a bin's Make subclip
        self.menu_list(seq, [
            "editbrain.new_sequence", ("bin.duplicate", TX.tr_later("Duplicate as a new version")), "editbrain.sequence_settings", "editbrain.match_sequence_to_clip", None,
            ("bin.load_source", TX.tr_later("Load in the source monitor")), ("bin.compare", TX.tr_later("Compare the chosen versions")), None,
            (TX.tr_later("Titles"), [("title.new", TX.tr_later("New title")), ("title.edit", TX.tr_later("Edit title")), None, ("titler.new", TX.tr_later("New Titler title"))]),
            (TX.tr_later("Captions"), [("captions.make", TX.tr_later("Make captions…")), ("captions.new_track", TX.tr_later("New caption track")), None,
                          ("captions.add", TX.tr_later("Add cue")), ("captions.split", TX.tr_later("Split cue at the playhead")), ("captions.join", TX.tr_later("Join cue with the next")), None,
                          ("captions.conform", TX.tr_later("Conform to the standard")), ("captions.styles", TX.tr_later("Caption styles…"))]),
            (TX.tr_later("Multicam"), _multicam.MENU)])
        _titles.matte_menu(self, seq)
        self.menu_list(seq, [
            None,
            (TX.tr_later("Render"), [("timeline.render_in_out", TX.tr_later("In to out (else the whole sequence)")), ("timeline.render_needed", TX.tr_later("Everything that needs it")),
                        ("timeline.render_items", TX.tr_later("The chosen clips, with their effects")), ("timeline.make_sub_master", TX.tr_later("Make sub-master…")), None,
                        ("timeline.delete_renders_in_out", TX.tr_later("Delete renders in to out")), ("timeline.keep_renders", TX.tr_later("Keep this sequence's renders")),
                        ("timeline.background_renders", TX.tr_later("Background rendering")), None,
                        ("renders.cache", TX.tr_later("Render cache…")), ("renders.delete_unused", TX.tr_later("Delete unused renders"))])])
        # The timeline's own grouping (its menu_groups), built as it opens: its ticks are live.
        self._commands_on_show(bar.addMenu(TX.tr("&Timeline")), "timeline", rest=False)
        # What is put on a clip or a cut. A tool's own controls (which mask tool, the brush,
        # the matte view) are with the tool, not here.
        self.menu_list(bar.addMenu(TX.tr("Effe&cts")), [
            ("transition.quick", TX.tr_later("Quick transition")), ("transition.box", TX.tr_later("Transition…")),
            (TX.tr_later("Add transition"), [("transition.dissolve", TX.tr_later("Dissolve")), ("transition.dip_black", TX.tr_later("Dip to black")), ("transition.dip_white", TX.tr_later("Dip to white")), None,
                                ("transition.wipe_left", TX.tr_later("Wipe left")), ("transition.wipe_right", TX.tr_later("Wipe right")), ("transition.wipe_up", TX.tr_later("Wipe up")),
                                ("transition.wipe_down", TX.tr_later("Wipe down"))]),
            ("transition.remove", TX.tr_later("Remove transition")),
            None,
            (TX.tr_later("Picture effect"), [("inspector.add_blur", TX.tr_later("Blur")), ("inspector.add_sharpen", TX.tr_later("Sharpen")), ("inspector.add_vignette", TX.tr_later("Vignette")),
                                ("inspector.add_mosaic", TX.tr_later("Mosaic")), None,
                                ("inspector.flip_horizontal", TX.tr_later("Flip horizontally")), ("inspector.flip_vertical", TX.tr_later("Flip vertically")), None,
                                ("inspector.remove_effects", TX.tr_later("Remove all effects"))]),
            (TX.tr_later("Mask"), [("inspector.add_mask_rectangle", TX.tr_later("Rectangle")), ("inspector.add_mask_ellipse", TX.tr_later("Ellipse")),
                      ("inspector.draw_mask", TX.tr_later("Draw a spline")), ("inspector.draw_polygon", TX.tr_later("Draw a polygon")),
                      ("inspector.add_mask_auto", TX.tr_later("Automatic mask")), ("inspector.add_mask_track", TX.tr_later("Track matte")), None,
                      ("inspector.remove_mask_source", TX.tr_later("Remove the chosen shape")), ("inspector.reset_mask", TX.tr_later("Remove the mask")),
                      ("inspector.reset_matte", TX.tr_later("Remove the track matte"))]),
            (TX.tr_later("Keyer"), [("keyer.add_chroma", TX.tr_later("Chroma key")), ("keyer.add_luma", TX.tr_later("Luma key")), ("keyer.add_difference", TX.tr_later("Difference key")), None,
                       ("keyer.add_garbage", TX.tr_later("Garbage matte")), ("keyer.add_holdout", TX.tr_later("Holdout")), None,
                       ("keyer.toggle", TX.tr_later("Key on or off"))]),
            (TX.tr_later("Stabilize"), [("stabilize.analyse", TX.tr_later("Analyze")), ("stabilize.toggle", TX.tr_later("On or off")), ("stabilize.lock", TX.tr_later("Lock or smooth")), None,
                           ("stabilize.off", TX.tr_later("Remove"))]),
            ("paint.window", TX.tr_later("Paint on the monitor")),
            None,
            (TX.tr_later("Color"), [("colour.layout", TX.tr_later("Color layout, in and out")), None,
                        ("colour.bypass", TX.tr_later("Bypass")), ("colour.reset", TX.tr_later("Reset")), ("colour.copy", TX.tr_later("Copy the correction")), ("colour.paste", TX.tr_later("Paste the correction")), ("colour.copy_to_uses", TX.tr_later("Copy to the clip's other uses")), None,
                        ("colour.import_look", TX.tr_later("Import a look LUT…")), ("colour.look_purpose", TX.tr_later("What this look is for…")), ("colour.viewing_lut", TX.tr_later("Viewing LUT on or off")), ("colour.isolate", TX.tr_later("Isolate: a second window"))]),
            (TX.tr_later("Sound"), [("window.eq", TX.tr_later("EQ")), ("window.noise_reduction", TX.tr_later("Noise Reduction")), None,
                       ("plugins.scan", TX.tr_later("Scan for plugins")), ("plugins.settings", TX.tr_later("Plugin settings…"))])])
        # What the production's AI policy governs (ai_policy_ui.GATED), and the policy itself.
        self.menu_list(bar.addMenu(TX.tr("&AI")), [
            ("window.assistant", TX.tr_later("Assistant")), None,
            ("gen.shot", TX.tr_later("Generate a shot…")), ("gen.still", TX.tr_later("Generate a still…")), ("gen.shot_from_frame", TX.tr_later("Generate a shot from this frame…")), None,
            ("gen.again", TX.tr_later("Make it again (another seed)")), ("gen.stop", TX.tr_later("Stop making")), ("gen.jobs", TX.tr_later("Show jobs")), None,
            ("window.dialogue", TX.tr_later("Dialogue")), None,
            "project.ai_policy", ("gen.settings", TX.tr_later("Generative AI settings…")), ("gen.setup", TX.tr_later("Set up ComfyUI…"))])
        m = bar.addMenu(TX.tr("&Window"))
        # Every panel, so one is always found here (the one place a command may be a second
        # time): Tools is the tool strip's list in its order, Other panels the rest.
        self.menu_list(m, [
            ("window.bins", TX.tr_later("Bins")), ("window.source", TX.tr_later("Source")), ("window.record", TX.tr_later("Record")), ("window.timeline", TX.tr_later("Timeline")),
            ("window.jobs", TX.tr_later("Jobs")),
            (TX.tr_later("Tools"), [(a, t) for _, a, t in STRIP_TOOLS]),
            (TX.tr_later("Other panels"), [("title.window", TX.tr_later("Title")), ("keyer.window", TX.tr_later("Keyer")), ("window.scopes", TX.tr_later("Scopes")), ("window.captions", TX.tr_later("Captions")),
                              ("window.sync", TX.tr_later("Sync")), ("window.find", TX.tr_later("Find")), None,
                              ("window.eq", TX.tr_later("EQ")), ("window.noise_reduction", TX.tr_later("Noise Reduction")), ("window.insert", TX.tr_later("Insert settings")), None,
                              ("window.interchange", TX.tr_later("Interchange")), ("window.generate", TX.tr_later("Generate")), ("window.dialogue", TX.tr_later("Dialogue")),
                              ("window.assistant", TX.tr_later("Assistant")), ("bin.project_media", TX.tr_later("Project media")), None,
                              (TX.tr_later("Plugin panels"), []), None,
                              ("shell.settings", TX.tr_later("Settings")), ("shell.keyboard", TX.tr_later("Keymap editor")), ("shell.buttons", TX.tr_later("Buttons")), ("help.contents", TX.tr_later("Help"))]),
            None,
            (TX.tr_later("Layouts"), [("shell.save_layout_as", TX.tr_later("Save layout as…")), (TX.tr_later("Saved layouts"), []), None,
                         ("shell.default_layout", TX.tr_later("Default layout")), ("shell.make_default_layout", TX.tr_later("Make this my default layout")),
                         ("shell.factory_layout", TX.tr_later("Factory layout")), ("shell.forget_default_layout", TX.tr_later("Forget my default layout"))]),
            (TX.tr_later("Toolbars"), [("shell.toolbar_top", TX.tr_later("Top toolbar")), ("shell.toolbar_side", TX.tr_later("Side toolbar")), ("window.monitor_buttons", TX.tr_later("Monitor buttons")),
                          ("shell.tool_strip", TX.tr_later("Tool strip"))]),
            (TX.tr_later("Interface"), [("shell.save_interface", TX.tr_later("Save the interface as a package…")), (TX.tr_later("Load an interface package"), []), None,
                           ("shell.default_interface", TX.tr_later("Start the default interface")), ("shell.my_interface", TX.tr_later("Back to my interface")),
                           ("shell.adopt_default_interface", TX.tr_later("Make the default interface mine")), None,
                           ("shell.interfaces_folder", TX.tr_later("Open the interfaces folder"))]),
            (TX.tr_later("Go to"), [("shell.go_to_bin", TX.tr_later("The bin used last")), ("shell.go_to_source", TX.tr_later("The source monitor")), ("shell.go_to_record", TX.tr_later("The record monitor")),
                       ("shell.go_to_timeline", TX.tr_later("The timeline")), None, ("shell.next_panel", TX.tr_later("Next panel")), ("shell.previous_panel", TX.tr_later("Previous panel"))]),
            None,
            ("shell.full_screen", TX.tr_later("Full screen")),
            (TX.tr_later("Panel"), [("shell.expand_panel", TX.tr_later("Maximize, or put it back")), ("shell.fold_panel", TX.tr_later("Fold, or open it"))]),
            ("shell.show_bins", TX.tr_later("Show the bins")),
            None,
            ("monitor.toggle_guides", TX.tr_later("Monitor guides")),
            (TX.tr_later("Waveforms"), [("monitor.toggle_waveform", TX.tr_later("Under the monitors")), ("monitor.waveform_closer", TX.tr_later("Closer")), ("monitor.waveform_wider", TX.tr_later("Wider")), None,
                           ("audio.wave_taller", TX.tr_later("Taller")), ("audio.wave_shorter", TX.tr_later("Shorter")), ("audio.wave_actual", TX.tr_later("As loud as they are"))])])
        recent = next(q for q in bar.findChildren(QtWidgets.QMenu) if q.title() == TX.tr("Open recent"))
        recent.aboutToShow.connect(lambda recent=recent: _projects_window.fill_recent_menu(self, recent))
        load = next(q for q in m.findChildren(QtWidgets.QMenu) if q.title() == TX.tr("Load an interface package"))
        load.aboutToShow.connect(lambda load=load: _interface_actions.fill_load_menu(self, load))
        self.menu_item(load, "shell.load_interface", TX.tr_later("From a file…"))  # filled as it opens; here for its key and help
        _interface_actions.notice(self, window)
        for title, key, action in ((TX.tr_later("Saved layouts"), LAYOUTS, "shell.use_layout"), (TX.tr_later("Saved keymaps"), KEYMAPS, "shell.use_keymap")):
            sub = next(q for q in bar.findChildren(QtWidgets.QMenu) if q.title() == TX.tr(title))
            sub.aboutToShow.connect(lambda sub=sub, key=key, action=action: self._fill(sub, key, action))
        sub = next(q for q in bar.findChildren(QtWidgets.QMenu) if q.title() == TX.tr("Layouts"))
        sub.aboutToShow.connect(lambda sub=sub: _shells.fill_menu(self, sub))  # the faces at its top
        sub = next(q for q in m.findChildren(QtWidgets.QMenu) if q.title() == TX.tr("Plugin panels"))
        sub.aboutToShow.connect(lambda sub=sub: self._fill_plugin_panels(sub))
        self.menu_list(bar.addMenu(TX.tr("&Help")), [
            ("shell.palette", TX.tr_later("Find a command…")), None,
            "help.context", "help.contents", None,
            "help.note_bug", "help.send_bug_note", "help.bug_notes", "help.shell_log", "help.slow_waits", "shell.screenshot", "shell.restart", None,
            "help.whats_new", "help.check_updates", "help.about"])
        self.show_keys()

    def menu_list(self, menu, items):
        """Entries into `menu` (menus() says how they are written). Their titles are
        marked where they are written (tr_later) and given in the language here."""
        menu.setToolTipsVisible(True)
        for it in items:
            if it is None:
                menu.addSeparator()
            elif isinstance(it, str):
                self.menu_item(menu, it)
            elif isinstance(it[1], list):
                self.menu_list(menu.addMenu(TX.tr(it[0])), it[1])
            else:
                self.menu_item(menu, it[0], it[1], it[2] if len(it) > 2 else None)

    def menu_item(self, menu, name, text=None, args=None):
        """An action on a menu, by its title, or `text` where the menu names it shortly
        (the full title then on hover); `args` given to it."""
        if name is None:
            menu.addSeparator()
            return
        if name not in A.ACTIONS:
            return  # a command not loaded here (a panel kind missing): left out
        run = {"action": name, "args": args} if args else name
        text = TX.tr(text) if text else text
        q = menu.addAction(text or A.ACTIONS[name].title, lambda: A.run(A.Context(self, self.focused_panel()), run))
        q.setData(name)  # F1 on it: its help
        q.setProperty("editbrain_args", bool(args))  # a choice given it here: the one command may be there once a choice
        if name in CHOSEN or name in self.panel_actions:  # one of a setting's choices, or a panel's switch: ticked when set
            q.setCheckable(name in CHOSEN)
            menu.aboutToShow.connect(lambda q=q, name=name: self._tick(q, name))
        if text and text != A.ACTIONS[name].title:
            q.setToolTip(A.ACTIONS[name].title)
        if name in _ai_policy_ui.GATED:  # grayed, saying why, where the production's AI policy doesn't allow it
            _ai_policy_ui.follow_menu(menu, q, name, self)
        self.menu_items.append((q, name))
        self.menu_texts[id(q)] = text or None

    def _tick(self, q, name):
        try:
            if name in CHOSEN:
                on = CHOSEN[name](self)
            else:  # a panel's command: its kind says whether it is a switch, and on (menu_checked)
                k = next((k for k in registry.panels.values() if any(pa.name == name for pa in k.actions)), None)
                on = k.cls.menu_checked(self, name) if k is not None and hasattr(k.cls, "menu_checked") else None
            q.setCheckable(on is not None)
            q.setChecked(bool(on))
        except (RuntimeError, Exception):  # noqa: BLE001  (gone, or the engine not answering: left as it was)
            pass

    def _fill_plugin_panels(self, menu):
        """The panels of one's own panel files, each by its title, as the menu opens: a
        file added, changed or taken away while the shell runs is listed as it is now."""
        menu.clear()
        for kind, title in A.plugin_panels():
            q = menu.addAction(title, lambda kind=kind: A.run(A.Context(self, self.focused_panel()),
                                                              {"action": "window.plugin_panel", "args": {"kind": kind}}))
            q.setData("window.plugin_panel")  # F1 on it: its help
            q.setProperty("editbrain_args", True)  # the one command, there once a panel
            q.setToolTip(kind)
        menu.setToolTipsVisible(True)
        if menu.isEmpty():
            menu.addAction(TX.tr("None loaded yet")).setEnabled(False)

    def _fill(self, menu, key, action):
        menu.clear()
        for n in sorted(self.named(key)):
            menu.addAction(n, lambda n=n: A.run(A.Context(self, self.focused_panel()), {"action": action, "args": {"name": n}}))
        if menu.isEmpty():
            menu.addAction(TX.tr("None saved yet")).setEnabled(False)

    def show_keys(self):
        """Each menu item with its key, as the keymap has it now (shown only: the keymap
        runs it, not Qt); a short title given it kept."""
        alive = []
        for q, name in self.menu_items:
            try:
                key = self.key_text(name)
                title = self.menu_texts.get(id(q)) or A.ACTIONS[name].title
                q.setText(f"{title}\t{key}" if key else title)
                alive.append((q, name))
            except RuntimeError:  # its window was closed
                pass
        self.menu_items = alive

    def key_text(self, name):
        found = A.keys_for(self.keymap, name)
        if {f"num{i}" for i in range(10)} <= {k for _, k in found}:
            return "Num 0–9"  # the number pad's digits all, as one
        return A.shown(found[0][1]) if found else ""

    def named(self, key):
        return self.engine.preferences(key).get(key) or {}

    def my_default(self):
        """The user's own default layout, if one is kept and still sound; else the factory one."""
        mine = self.named(MY_DEFAULT) or None
        return mine if mine and not L.check(mine) else L.default()

    def default_layout(self):
        self.apply(self.my_default(), place=True)

    def factory_layout(self):
        self.apply(L.default(), place=True)

    def make_default_layout(self, forget=False):
        if forget:
            self.engine.set_preference(MY_DEFAULT, remove=True)
            self.say(TX.tr("Default layout: the factory one again"))
            return
        self.engine.set_preference(MY_DEFAULT, L.lasting(self.snapshot()))
        self.say(TX.tr("Default layout: this one, from now on"))

    def save_as(self, name=None):
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.windows[0], TX.tr("Save layout"), TX.tr("Name:"))
            if not ok or not name:
                return
        named = self.engine.preferences(LAYOUTS).get(LAYOUTS, {})
        named[name] = L.lasting(self.snapshot())
        self.engine.set_preference(LAYOUTS, named)

    def use_layout(self, name):
        layout = self.named(LAYOUTS).get(name)
        if layout is None:
            raise RuntimeError(TX.tr("no layout {name}", name=repr(name)))
        problem = L.check(layout)
        if problem:
            raise RuntimeError(problem)
        self.apply(layout, place=True)

    # Keys.

    def set_keymap(self, keymap):
        """Use a keymap: its changes, or a whole one (kept as its changes)."""
        problem = A.check(keymap)
        if problem:
            raise RuntimeError(problem)
        A.use_base(A.base_of(keymap))
        self.changes = A.changes_of(keymap)
        self.keymap = A.applied(self.changes)
        self.engine.set_preference(KEYMAP, A.kept(self.changes))
        self.publish_keys()
        self.show_keys()

    def save_keymap_as(self, name=None):
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.windows[0], TX.tr("Save keymap"), TX.tr("Name:"))
            if not ok or not name:
                return
        named = self.named(KEYMAPS)
        named[name] = A.kept(self.changes)
        self.engine.set_preference(KEYMAPS, named)

    def use_keymap(self, name):
        km = self.named(KEYMAPS).get(name)
        if km is None:
            raise RuntimeError(TX.tr("no keymap {name}", name=repr(name)))
        self.set_keymap(km)

    def palette(self, panel):
        self.palette_popup.open(panel, QtWidgets.QApplication.activeWindow() or self.windows[0])

    # Focus.

    def panel_of(self, w):
        """The panel a widget is in (its tab bar counts as its current panel), or None."""
        while w is not None:
            if isinstance(w, GroupBar):
                c = w.group.currentWidget()
                return c.panel if c is not None else None
            # A Host's panel, its description: a panel's own widgets may keep their panel
            # object under the same name (the Edit list's rows do).
            p = getattr(w, "panel", None)
            if isinstance(p, dict) and self.widgets.get(p.get("id")) is w:
                return p
            w = w.parentWidget()
        return None

    def focused_panel(self):
        p = self.widgets.get(self.focused)
        return p.panel if p is not None else None

    def clicked(self, w):
        p = self.panel_of(w)
        if p is not None and p["kind"] not in BAR_KINDS:
            # A text field in another panel still typing (a monitor's picture takes no
            # focus of its own): its typing ends, so the keys are the clicked panel's
            # and Space plays rather than typing a space.
            f = QtWidgets.QApplication.focusWidget()
            if isinstance(f, Keys.TEXT) and f is not w:
                fp = self.panel_of(f)
                if fp is not None and fp["id"] != p["id"]:
                    f.clearFocus()
            self.focus(p["id"])

    def focus(self, panel_id, keep_monitor=False):
        """Focus a panel, as a click does: a monitor becomes the active one, and the
        timeline makes record active (unless keep_monitor)."""
        self.focused = panel_id
        p = self.widgets[panel_id].panel
        if p["kind"] == "bin" and self.last_focused.get("bin") != panel_id:
            self.last_focused["bin"] = panel_id
            self.bins_shown()
        self.last_focused[p["kind"]] = panel_id
        role = p["args"].get("monitor", "record") if p["kind"] == "monitor" else "record" if p["kind"] == "timeline" and not keep_monitor else None
        if role:
            try:
                self.engine.set_monitor(role)
            except Exception as e:  # noqa: BLE001
                self.say(f"{role} monitor: {e}")
        for w in self.windows:
            for g in w.findChildren(Group):
                bar = g.tabBar()
                on = any(g.widget(i).panel["id"] == panel_id for i in range(g.count()))
                if bar.property("focused") != on:
                    bar.setProperty("focused", on)
                    bar.update()

    def show_panel(self, panel_id, keep_monitor=False):
        """Bring a panel forward (its page, its tab, its window) and focus it, keys and
        all, as clicking it would."""
        h = self.widgets.get(panel_id)
        if h is None:
            return False
        _shells.revealing(self, h)  # in a face's drawer: the drawer out
        self.unfold_for(h)  # asked for while folded: open
        for st in self.stacks():  # in a closed bin column: the column open
            if st.isHidden() and st.isAncestorOf(h):
                self.open_bin_area(st)
        # Folded away by a maximized panel: the window put back as it was first, or the
        # panel is brought forward where nobody can see it (Find performances, from a
        # maximized timeline, seemed to do nothing).
        if self.expanded is not None and any(x is h or x.isAncestorOf(h) for _, ws, _ in self.expanded for x in ws):
            self.expand()
        for w in self.windows:
            for i in range(w.stack.count()):
                page = w.stack.widget(i)
                if page is h or page.isAncestorOf(h):
                    if w.pages.currentIndex() != i:
                        w.pages.setCurrentIndex(i)
                    if not w.isActiveWindow():  # asking the window manager costs up to 90 ms
                        # Raised too: with two windows one over the other (the bins in
                        # the second, both maximized), the tool strip's Bins brought the
                        # bins forward behind the window in front, and seemed to do
                        # nothing.
                        w.raise_()
                        w.activateWindow()
        group = h.parentWidget()
        while group is not None and not isinstance(group, Group):
            group = group.parentWidget()
        if group is not None:
            group.setCurrentWidget(h)
        self.focus(panel_id, keep_monitor=keep_monitor)
        # The keyboard to its first widget that takes it (a bin's list or frames).
        target = next((c for c in h.findChildren(QtWidgets.QWidget)
                       if c.isVisible() and c.focusPolicy() & QtCore.Qt.FocusPolicy.TabFocus and not isinstance(c, QtWidgets.QTabBar)), h)
        target.setFocus(QtCore.Qt.FocusReason.ShortcutFocusReason)
        return True

    def showing(self):
        """The panels showing, window by window, top to bottom and left to right."""
        out = []
        for wi, w in enumerate(self.windows):
            for pid, h in self.widgets.items():
                if h.isVisible() and h.window() is w:
                    at = h.mapTo(w, QtCore.QPoint(0, 0))
                    out.append((wi, at.y(), at.x(), pid))
        return [pid for *_, pid in sorted(out)]

    def next_panel(self, step=1):
        ids = self.showing()
        if not ids:
            return
        i = ids.index(self.focused) if self.focused in ids else -1
        self.show_panel(ids[(i + step) % len(ids)])

    def go_to_kind(self, kind, monitor=None, keep_monitor=False):
        """Focus the panel of `kind` used last (a monitor by its role), else the first
        one open; a bin, else the Bins panel."""
        def fits(pid):
            p = self.widgets[pid].panel
            return p["kind"] == kind and (monitor is None or p["args"].get("monitor", "record") == monitor)
        pid = self.last_focused.get(kind) if monitor is None else None
        if pid not in self.widgets or not fits(pid):
            pid = next((i for i in self.widgets if fits(i)), None)
        if pid is None and kind == "bin":
            pid = next((i for i in self.widgets if self.widgets[i].panel["kind"] == "bins"), None)
        if pid is None:
            self.say(TX.tr("no {kind} is open", kind=kind) if not monitor else TX.tr("no {monitor} monitor is open", monitor=monitor))
            return
        self.show_panel(pid, keep_monitor=keep_monitor)

    # The interface's size and the panels' text.

    def rescale(self, scale):
        """Use the interface size the preference names: the shell starts again at it (Qt
        fixes its scale at start), the engine and the project carrying on; while playing,
        once play stops."""
        if not isinstance(scale, (int, float)) or not 100 <= scale <= 300:
            self.say(TX.tr("the interface size is from 100 to 300 percent, not {scale}", scale=repr(scale)))
            return
        self.scale_owed = False
        if round(scale) == self.scale:
            return
        if self.playing:
            self.scale_owed = True
            self.say(TX.tr("the interface goes to {percent}% when play stops", percent=round(scale)))
            return
        if self.relaunch is None:  # run inside something else (a check): it cannot start again
            self.say(TX.tr("the interface goes to {percent}% when editbrain starts again", percent=round(scale)))
            return
        self.say(TX.tr("the interface goes to {percent}%", percent=round(scale)))
        self.quit(relaunch=True)

    def show_settings(self, area=None, find=None):
        """The Settings panel (kinds/settings_panel.py), brought forward at `area`: a page
        of its own after the one in front if the layout has none."""
        pid = next((i for i, h in self.widgets.items() if h.panel["kind"] == "settings"), None)
        if self.focused is not None and self.focused != pid:
            self.settings_came_from = self.focused  # where Escape in Settings goes back to
        if pid is None:
            # A page of its own after the one in front, the whole window wide (beside the
            # bins it was too narrow to read); a panel like any other, moved where one likes.
            pid = "settings"
            self.open_panel({"id": pid, "kind": "settings", "title": TX.tr_later("Settings")}, next_to=None)
            where = L.find(self.snapshot(), pid)
            if where is not None:
                win = self.snapshot()["windows"][where[0]]
                self.move(pid, {"page": where[1], "at": win.get("page", where[1]) + 1})
        self.show_panel(pid)
        if self.settings_window is None:  # its panel didn't build: a window instead, as before
            self.settings_window = _settings.SettingsWindow(self)
        self.settings_window.open(area=area, find=find)

    def panel_font(self, kind, name="ui"):
        """A theme font at a panel kind's text size ("shell.text_size")."""
        f = self.theme.font(name)
        pct = self.text_sizes.get(panels.text_key(kind), 100)
        if isinstance(pct, (int, float)) and pct != 100 and pct > 0:
            f.setPointSizeF((f.pointSizeF() if f.pointSizeF() > 0 else QtWidgets.QApplication.font().pointSizeF()) * pct / 100)
        return f

    def full_screen(self):
        if self.refused():
            return
        w = QtWidgets.QApplication.activeWindow() or self.windows[0]
        w.showNormal() if w.isFullScreen() else w.showFullScreen()

    # The rest.

    def ask(self, text, choices, default=None):
        """Ask the user to choose: `choices` is {key: button text}; the key chosen, or
        None for Cancel. Enter is Cancel unless `default` names a choice: many of these
        delete things. A check answers through `answers` (keys, used in turn)."""
        if self.answers:
            return self.answers.pop(0)
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "editbrain", text, parent=QtWidgets.QApplication.activeWindow())
        buttons = {box.addButton(label, QtWidgets.QMessageBox.ButtonRole.AcceptRole): key for key, label in choices.items()}
        cancel = box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        # Qt would make the first button added the default (Enter then deletes).
        box.setDefaultButton(next((b for b, key in buttons.items() if key == default and default is not None), cancel))
        box.exec()
        return buttons.get(box.clickedButton())

    def tell(self, text):
        """Something that must be seen (work asked for that made nothing, and why): said
        in the status bar and the log, kept in `told`, and shown in a box to press OK
        on. A check has no one to press it: it reads `told`."""
        self.say(" ".join(text.split()))
        self.told = [*getattr(self, "told", []), text]
        if os.environ.get(CHECKING):
            return
        QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Information, "editbrain", text, QtWidgets.QMessageBox.StandardButton.Ok,
                              parent=QtWidgets.QApplication.activeWindow()).exec()

    def type_in(self, title, text, password=False):
        """Ask the user to type a line (shown as dots for a password); what was typed, or
        None for Cancel. A check answers through `answers`, as ask does."""
        if self.answers:
            return self.answers.pop(0)
        echo = QtWidgets.QLineEdit.EchoMode.Password if password else QtWidgets.QLineEdit.EchoMode.Normal
        got, ok = QtWidgets.QInputDialog.getText(QtWidgets.QApplication.activeWindow(), title, text, echo)
        return got if ok else None

    def pick(self, title, text, items, current=0):
        """Ask the user to pick one of `items` (texts) from a list; the one picked, or
        None for Cancel. A check answers through `answers`, as ask does."""
        if self.answers:
            return self.answers.pop(0)
        got, ok = QtWidgets.QInputDialog.getItem(QtWidgets.QApplication.activeWindow(), title, text, list(items), current, False)
        return got if ok else None

    def say(self, text):
        print(f"shell: {text}", flush=True)
        _errors.log(text)
        if self.windows:
            self.windows[0].statusBar().showMessage(text, 10_000)

    def still_going(self):
        """The renders and ingests not finished: (renders, ingests)."""
        try:
            st = self.engine.status()
        except Exception:  # noqa: BLE001  (the engine gone: nothing to wait for)
            return [], []
        # Ingest paused: those waiting wait whatever happens (unless the engine is to
        # stop, which cancels them); those running finish.
        waiting = not st.ingest_paused or self.stopping_engine
        return ([r for r in st.renders if r.state in ("queued", "rendering", "held")],
                [j for j in st.ingest if j.state == "running" or (j.state == "queued" and waiting)])

    def ask_waiting(self):
        """Files an ingest left waiting when it stopped part way (the engine lists them as
        waiting, not started): said when editbrain opens, to carry on or not, never
        ingested out of sight."""
        try:
            waiting = [j for j in self.engine.status().ingest if j.state == "waiting"]
        except Exception:  # noqa: BLE001
            return
        if not waiting:
            return
        n = len(waiting)
        lib = os.path.basename(waiting[0].library)
        choice = self.ask(TX.trn("{n} file were left waiting to ingest into {library} when an ingest stopped part way "
                                 "(editbrain or its engine closed while it went). They start only if you say so.",
                                 "{n} files were left waiting to ingest into {library} when an ingest stopped part way "
                                 "(editbrain or its engine closed while it went). They start only if you say so.", n, library=lib),
                          {"carry": TX.tr("Carry on ingesting"), "show": TX.tr("Show them")})
        if choice == "carry":
            self.engine.carry_on_ingest()
            self.say(TX.trn("Carrying on with {n} file left waiting from before (Window ▸ Jobs)", "Carrying on with {n} files left waiting from before (Window ▸ Jobs)", n))
        if choice in ("carry", "show"):
            _jobs.open_popup(self)
        else:
            self.say(TX.trn("{n} file left waiting to ingest from before: Window ▸ Jobs has them", "{n} files left waiting to ingest from before: Window ▸ Jobs has them", n))

    def quit(self, relaunch=False, stop_engine=False):
        """Save and quit; with `relaunch`, to start again at a new size. Asked to quit
        wins over starting again, whichever came first. While a render or an ingest is
        going, asks first: quit and leave them going in the engine, quit once they
        finish, or cancel them and quit. With `stop_engine`, the engine stops too (the
        work still going canceled, or waited for, as asked). Whether it is quitting."""
        if not relaunch:
            self.relaunching = False
        if stop_engine:
            self.stopping_engine = True
        if self.quitting:
            if not relaunch:  # quitting to start again: this quit wins
                self.quit_asked = True
            return True
        renders, ingests = self.still_going() if not relaunch and self.quit_waiting is None else ([], [])
        if not renders and not ingests and not relaunch and self.quit_waiting is None:
            try:
                left = [j for j in self.engine.status().ingest if j.state == "waiting"]
            except Exception:  # noqa: BLE001
                left = []
            if left and self.ask(TX.trn("{n} file left waiting to ingest from before, not started. They stay waiting, and editbrain asks about them when it opens.",
                                        "{n} files left waiting to ingest from before, not started. They stay waiting, and editbrain asks about them when it opens.", len(left)),
                                 {"quit": TX.tr("Quit")}) is None:
                return False
        if renders or ingests:
            if renders and ingests:
                going = TX.tr("{renders} and {ingesting} still going.", renders=TX.trn("{n} render", "{n} renders", len(renders)),
                              ingesting=TX.trn("{n} file ingesting", "{n} files ingesting", len(ingests)))
            elif renders:
                going = TX.trn("{n} render still going.", "{n} renders still going.", len(renders))
            else:
                going = TX.trn("{n} file ingesting still going.", "{n} files ingesting still going.", len(ingests))
            many = bool(renders and ingests or len(renders) + len(ingests) > 1)
            if self.stopping_engine:
                choices = {"wait": TX.tr("Stop once they finish"), "cancel": TX.tr("Cancel them, quit and stop the engine") if many else TX.tr("Cancel it, quit and stop the engine")}
            else:
                choices = {"go": TX.tr("Quit; they carry on in the engine"), "wait": TX.tr("Quit once they finish"), "cancel": TX.tr("Cancel them and quit") if many else TX.tr("Cancel it and quit")}
            choice = self.ask(going, choices)
            if choice is None:
                self.stopping_engine = False
                return False
            if choice == "wait":
                self.quit_waiting = QtCore.QTimer(interval=1000)
                self.quit_waiting.timeout.connect(lambda: None if any(self.still_going()) else self.quit())
                self.quit_waiting.start()
                self.say(TX.tr("Quitting once they finish (Quit again quits now, leaving them going)"))
                return False
            if choice == "cancel":
                for r in renders:
                    try:
                        self.engine.cancel_render(r.id)
                    except Exception as e:  # noqa: BLE001
                        self.say(f"canceling a render: {e}")
                for lib in {j.library for j in ingests}:
                    try:
                        self.engine.cancel_ingest(lib, [j.job for j in ingests if j.library == lib])
                    except Exception as e:  # noqa: BLE001
                        self.say(TX.tr("canceling an ingest: {problem}", problem=e))
        if self.quit_waiting is not None:
            self.quit_waiting.stop()
        self.relaunching = relaunch and not self.quit_asked
        self.timer.stop()
        if self.screening is not None:
            s, self.screening = self.screening, None
            s.leave()
        # The engine may be gone (restarted, stopped): quit all the same, whatever fails.
        try:
            self.save()
        except Exception as e:  # noqa: BLE001
            print(f"shell: the layout was not saved: {e}", flush=True)
        self.quitting = True
        try:
            self.close()
        except Exception as e:  # noqa: BLE001
            print(f"shell: closing: {e}", flush=True)
        finally:
            if self.stopping_engine:
                try:
                    self.engine.stop_engine()  # what is still going canceled there, if any
                except Exception as e:  # noqa: BLE001
                    print(f"shell: stopping the engine: {e}", flush=True)
            QtWidgets.QApplication.quit()
        return True

    def close(self):
        """Take the interface down, the application left running: panels closed (the
        monitors let the engine go), windows gone, nothing more watched or streamed."""
        if self.title_edit is not None:
            try:
                self.title_edit.end()  # typing kept, a drag let go
            except Exception as e:  # noqa: BLE001
                print(f"shell: ending the title's editing: {e}", flush=True)
        if self.startup_prompt is not None:
            try:
                self.startup_prompt.close()  # its own loop ends with it (startup.choose)
            except Exception as e:  # noqa: BLE001
                print(f"shell: closing the start's prompt: {e}", flush=True)
        self.timer.stop()
        self.theme_timer.stop()
        self.kinds.timer.stop()
        for watch in (self.theme_watch, self.kinds.watch):
            for f in watch.files() + watch.directories():
                watch.removePath(f)
        self.events.stream.close()
        QtWidgets.QApplication.instance().removeEventFilter(self.keys)
        for name in self.panel_actions:  # this shell's: a shell made after has its own
            A.ACTIONS.pop(name, None)
        self.panel_actions = set()
        self.palette_popup.hide()
        self.palette_popup.deleteLater()
        for h in self.widgets.values():
            h._close()
        self.quitting = True  # the windows close without asking
        for w in self.windows:
            w.close()
            w.deleteLater()
        self.windows = []


@A.action("shell.tool_strip", "Tool strip")
def tool_strip(ctx, shown=None):
    """Open or close the tool strip down the window's left (shown: true for open, false for
    closed, else the other way). Closed, it is its chevron alone, never gone, the chevron
    opening it again; each tool's command shows it over the bins either way. Not while
    playing: it resizes the monitors."""
    win = ctx.shell.windows[0] if ctx.shell.windows else None
    strip = getattr(win, "tool_strip", None)
    if strip is None:
        return None
    on = strip.compact if shown is None else bool(shown)
    if on != strip.compact:
        return on
    if ctx.shell.playing:
        ctx.shell.refused()
        return not on
    strip.set_compact(not on)
    ctx.shell.changed()
    return on


@A.action("shell.fold_panel", "Fold this panel, or open it")
def fold_panel(ctx, panel=None, folded=None):
    """Fold a panel's group of tabs to a strip where it is (panel: its id; else the one
    under the mouse, else the focused one), its panels' names along the strip, what is
    beside it taking its room; or open it again at the size it had (folded: true or
    false, else the other way). A click on the strip opens it too, as does asking for a
    panel in it. It stays as it was left, kept with the layout. A group with nothing
    showing beside it stays, as does one whose fold would resize a monitor while
    playing, and it says so."""
    sh = ctx.shell
    pid = panel or sh.panel_under_pointer() or sh.focused
    if pid not in sh.widgets:
        sh.say(TX.tr("No panel to fold"))
        return False
    g = sh.group_of(pid)
    now = sh.fold_of(g) is not None
    on = (not now) if folded is None else bool(folded)
    if on and not now:
        _, _, why = sh.fold_place(g)
        if why:
            sh.say(f"{sh.widgets[pid].panel['title']} stays: {why}")
            return False
    return sh.fold_group(g, on)


@A.action("shell.fold_bins", "Fold the Bins list")
def fold_bins(ctx, folded=None):
    """Fold the Bins list (the folders and bins beside the open bins) to a strip where it
    is, what is beside it taking its width, or open it again (folded: true or false, else
    the other way): shell.fold_panel of the Bins panel."""
    if "bins" not in ctx.shell.widgets:
        ctx.shell.say(TX.tr("The Bins panel is closed"))
        return False
    return fold_panel(ctx, panel="bins", folded=folded)


@A.action("shell.show_bins", "Show the bins")
def show_bins(ctx):
    """The bin area again, in place of the tool showing over it (also Esc in the tool, or
    Bins at the top of the tool strip)."""
    ctx.shell.show_bins()
