"""Bins: the Bins panel, the project's folders and bins, and a bin, its clips and
sequences in a list. Both are the engine's: bins are editbrain.bin objects
(editbrain.name, editbrain.parent, editbrain.contents) and folders editbrain.folder, so
every change is an edit, undone like any other and seen by every client; how a bin was
left (its columns, their widths, its sort) is its view, kept and never undone.

Deleting a bin or folder asks first, then moves it into the project's Trash (a folder
of its own), undoable; nothing in it goes until the Trash is emptied. Files or folders dragged onto
a bin from the desktop are ingested (into the shell.ingest_library preference's library,
else a "<project> media" folder beside the project) and come into the bin as clips as
each is done. A clip double-clicked goes into the source monitor, a sequence into the
record monitor.

A bin's columns: the built-in ones (name, duration, tracks, color, start and end
timecode, marks, size, rate, reel, recorded as, made, online) and the project's own fields
(editbrain.fields, [{"key", "name"}]): made from the header's menu, each a clip
property editbrain.field.<key>, typed into in place."""

import collections
import json
import math
import os
import time
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import compare as C
from editbrain_shell import alpha
from editbrain_shell import channels
from editbrain_shell import billboards as BB
from editbrain_shell import colours as CO
from editbrain_shell import generated as GE
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import incoming as IN
from editbrain_shell import menus as M
from editbrain_shell import sharing as SH
from editbrain_shell import syncmode as SM
from editbrain_shell.ingest_again import ask_originals, ask_resume, ask_there, choose_location, copied_first_words, ingest_plan

BIN, FOLDER, CLIP = "editbrain.bin", "editbrain.folder", "editbrain.clip"
MULTICAM = "editbrain.multicam"  # a multicam clip: listed, shown and loaded as a clip is, marked as what it is
CLIPS = (CLIP, MULTICAM)
SCENE_OF = "editbrain.scene_of"  # on a bin: it holds a script scene's takes for the Page (pages.py), not shown as a bin
NAME, PARENT, CONTENTS, COLOR = "editbrain.name", "editbrain.parent", "editbrain.contents", "editbrain.color"
TRASH = "editbrain.trash"  # true on the project's Trash folder
CAME_BACK = "editbrain.came_back"  # on a bin something was brought back into: {"at", "from"}
KEPT = "editbrain.travel_original"  # on a sequence kept as it was before its first change in a travel copy
KEPT_TIP = TX.tr_later("As it was before its first change in this travel copy, kept beside its new version. It is what is at home, so it is not brought back unless it is changed.")
FIELDS = "editbrain.fields"  # project property: the fields made for bins, [{"key", "name"}]
FIELD = "editbrain.field."  # a clip's value for a field: editbrain.field.<key>
COLUMNS, WIDTHS, SORT = "bin.columns", "bin.widths", "bin.sort"  # view values on a bin
MODE, PLACES, SIZES, FRAME_WIDTH = "bin.mode", "bin.places", "bin.sizes", "bin.frame_width"  # frame view's, on a bin
SCROLL = "bin.scroll"  # view value on a bin: where it was scrolled to when closed, {"frames": [x, y], "list": y}
STACK_R = 8  # a stack's corners, in pixels
MAP_LANES = 12  # a sequence's small timeline shows at most this many tracks
STACKS = "bin.stacks"  # view value on a bin: [{"ids": [top, ...], "name"?}]
NOTE, DOCUMENT, IMAGE = "editbrain.note", "editbrain.document", "editbrain.image"  # what a clip holds besides its tracks
TEXT, URL, FILE, WHOLE = "editbrain.text", "editbrain.url", "editbrain.file", "editbrain.whole_clip"
SUBCLIP_OF, RANGE = "editbrain.subclip_of", "editbrain.range"  # a subclip: the clip it plays a range of, [in, dur]
SHOT_SCRIPT = "editbrain.shot_script"  # on a shot version's clip: the script that made it, kept in the project ({"file", "name", "app"})
HELD = [(NOTE, TX.tr_later("Notes")), (DOCUMENT, TX.tr_later("Documents")), (IMAGE, TX.tr_later("Images"))]
OTHER = "other"  # any other kind of annotation (a plugin's), shown together
ICON = 16
HEADER_H = 20  # an open frame's contents: what they are, over them
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
# Stills: one frame each, held as long as they are cut in. Dropped on a clip's frame a
# picture is kept with the clip (a reference), as before; anywhere else it comes in.
STILL_TYPES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".exr", ".dpx", ".tga"}
MEDIA_TYPES = {".mov", ".mp4", ".mxf", ".avi", ".mkv", ".m4v", ".mts", ".wav", ".aif", ".aiff", ".mp3", ".m4a", ".flac", ".r3d", ".braw",
               *STILL_TYPES}
THUMBNAIL = "editbrain.thumbnail"  # view value on a clip: its bin frame, flicks into it
SNAP_GAP = "bin.snap_gap"  # preference: the gap frames snap to, pixels
CLIP_COLOUR = "bin.clip_colour"  # preference: the color a clip has until it is given one, "#rrggbb"
DEFAULT_CLIP_COLOUR = "#6a6a6a"
NO_COLOUR = "none"  # a clip's editbrain.color: no color, not even the one clips start with
OUTLINE = 3  # a frame's color, round its picture, pixels
MAP = "bin.map"  # preference: every bin's map in frame view: {"on", "corner" ("br", "bl", "tr", "tl"), "width" pixels}
MAP_WIDTH = (100, 600, 200)  # the map's narrowest, widest and first width, pixels
LABEL_H = 18  # a frame's name, under its picture (taller for larger text)
SNAP_PX = 8  # how near an edge snaps
INGEST_LIBRARY = "shell.ingest_library"  # preference: the library dropped files go into
START_COLUMNS = ["name", "duration", "tracks", "color"]
FLICKS = 705_600_000
MIME = "application/x-editbrain-objects"  # dragged bins, folders, clips: a JSON list of ids
MEDIA_MIME = "application/x-editbrain-media"  # media files dragged from the Project media tab: [{"key", "name"}]


def takes(m):
    """Whether a bin takes what is dragged: files, objects or media from the Project media tab."""
    return m.hasUrls() or m.hasFormat(MIME) or m.hasFormat(MEDIA_MIME)


def timecode(flicks, rate):
    """Flicks as non-drop timecode at the rate's whole frames a second."""
    fps = round(rate[0] / rate[1])
    n = flicks * rate[0] // (FLICKS * rate[1])
    sign = "-" if n < 0 else ""
    n = abs(n)
    return f"{sign}{n // (fps * 3600) % 24:02d}:{n // (fps * 60) % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"


def duration(flicks, rate):
    fps = round(rate[0] / rate[1])
    n = flicks * rate[0] // (FLICKS * rate[1])
    return f"{n // (fps * 3600):02d}:{n // (fps * 60) % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"


def held_kind(kind):
    return kind if kind in (NOTE, DOCUMENT, IMAGE) else OTHER


def held(anns):
    """A target's annotations by the kind a bin shows them as, each kind in time order."""
    out = {}
    for a in sorted(anns, key=lambda a: (a.get("start", 0), a["id"])):
        out.setdefault(held_kind(a["kind"]), []).append(a)
    return out


def held_title(kind):
    title = dict(HELD).get(kind)
    return TX.tr(title) if title else TX.tr("Other")


def doc_name(url):
    u = QtCore.QUrl(url)
    return u.fileName() or u.host() or url


def draw_icon(p, kind, r, color):
    """A small picture of a kind of content, in `r`."""
    P = QtCore.QPointF
    p.save()
    p.setPen(QtGui.QPen(color, 1.2))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    m = r.adjusted(r.width() * 0.2, r.height() * 0.15, -r.width() * 0.2, -r.height() * 0.15)
    if kind == NOTE:
        p.drawRoundedRect(m, 1.5, 1.5)
        for k in (1, 2, 3):
            y = m.top() + m.height() * k / 4
            p.drawLine(P(m.left() + m.width() * 0.2, y), P(m.right() - m.width() * 0.2, y))
    elif kind == DOCUMENT:
        f = m.width() * 0.4
        p.drawPolygon(QtGui.QPolygonF([m.topLeft(), P(m.right() - f, m.top()), P(m.right(), m.top() + f), m.bottomRight(), m.bottomLeft()]))
        p.drawPolyline(QtGui.QPolygonF([P(m.right() - f, m.top()), P(m.right() - f, m.top() + f), P(m.right(), m.top() + f)]))
    elif kind == IMAGE:
        m = r.adjusted(r.width() * 0.12, r.height() * 0.22, -r.width() * 0.12, -r.height() * 0.22)
        p.drawRect(m)
        p.drawPolyline(QtGui.QPolygonF([P(m.left(), m.bottom()), P(m.left() + m.width() * 0.4, m.top() + m.height() * 0.4),
                                        P(m.left() + m.width() * 0.65, m.bottom() - m.height() * 0.3), P(m.right(), m.top() + m.height() * 0.5)]))
    else:
        c, h = m.center(), min(m.width(), m.height()) / 2
        p.drawPolygon(QtGui.QPolygonF([P(c.x(), c.y() - h), P(c.x() + h, c.y()), P(c.x(), c.y() + h), P(c.x() - h, c.y())]))
    p.restore()


def dotted(icon, color, view):
    """`icon` with a dot in its corner, at the size `view` draws icons."""
    n = view.style().pixelMetric(QtWidgets.QStyle.PixelMetric.PM_SmallIconSize)
    pm = icon.pixmap(n, n)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(color)
    r = n / 4.5
    p.drawEllipse(QtCore.QPointF(n - r, r), r, r)
    p.end()
    return QtGui.QIcon(pm)


def name_of(o):
    return o["props"].get(NAME) or f"{o['kind'].split('.')[-1]} {o['id']}"


# The Bins panel.

def lock_path(r):
    """A padlock in `r`, as a path to fill."""
    p = QtGui.QPainterPath()
    w = r.width()
    body = QtCore.QRectF(r.left(), r.top() + r.height() * 0.45, w, r.height() * 0.55)
    p.addRoundedRect(body, w * 0.15, w * 0.15)
    shackle = QtGui.QPainterPath()
    shackle.addEllipse(QtCore.QRectF(r.left() + w * 0.2, r.top(), w * 0.6, r.height() * 0.8))
    inner = QtGui.QPainterPath()
    inner.addEllipse(QtCore.QRectF(r.left() + w * 0.35, r.top() + r.height() * 0.15, w * 0.3, r.height() * 0.5))
    return p.united(shackle.subtracted(inner))


def draw_hold(p, theme, rect, state, who, band=True):
    """Whose a row is, drawn into `rect`: a band down its left edge, and at its right
    "You" (green) or a padlock and their name (red). Returns the room the tag took."""
    if state is None:
        return 0
    c = theme.color(state)
    p.save()
    if band:
        p.fillRect(QtCore.QRect(rect.left(), rect.top() + 1, 3, rect.height() - 2), c)
    f = p.font()
    f.setPointSizeF(max(6.0, f.pointSizeF() * 0.85))
    f.setBold(True)
    p.setFont(f)
    text = TX.tr("You") if state == "yours" else who
    fm = QtGui.QFontMetrics(f)
    tw = fm.horizontalAdvance(text)
    x = rect.right() - 6 - tw
    p.setPen(c)
    p.drawText(QtCore.QRect(x, rect.top(), tw + 2, rect.height()), int(QtCore.Qt.AlignmentFlag.AlignVCenter), text)
    used = tw + 8
    if state == "locked":
        s = fm.height() * 0.6
        lr = QtCore.QRectF(x - s - 4, rect.center().y() - s / 2, s * 0.8, s)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillPath(lock_path(lr), c)
        used += s + 4
    p.restore()
    return used


class HoldMarks(QtWidgets.QStyledItemDelegate):
    """The bins tree's rows with who holds each bin."""

    def __init__(self, owner):
        super().__init__(owner.tree if hasattr(owner, "tree") else None)
        self.owner = owner

    def paint(self, p, option, index):
        super().paint(p, option, index)
        oid = index.data(QtCore.Qt.ItemDataRole.UserRole)
        hs = SH.holds(self.owner.ctx._shell)
        h = hs.held.get(oid)
        if h is not None:
            draw_hold(p, self.owner.ctx._shell.theme, option.rect, hs.state(oid), h.user)


class Tree(QtWidgets.QTreeWidget):
    """Folders and bins; dragging them into a folder (or out to the top) moves them
    there, by the engine, and the tree is read again from it."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setHeaderHidden(True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        # F2 is bins.rename, which renames what is chosen: Qt's own trigger edits the
        # current item, which a reload sets to the first row.
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setExpandsOnDoubleClick(False)
        # A slow second click on the one chosen renames it, as in a file manager: after
        # the double-click time, so a double-click still opens.
        self.slow = QtCore.QTimer(self, singleShot=True, interval=QtWidgets.QApplication.doubleClickInterval() + 50)
        self.slow.timeout.connect(lambda: owner.rename())

    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        again = (it is not None and e.button() == QtCore.Qt.MouseButton.LeftButton and not e.modifiers()
                 and it.isSelected() and len(self.selectedItems()) == 1)
        super().mousePressEvent(e)
        if again:
            self.slow.start()

    def mouseMoveEvent(self, e):
        if e.buttons():
            self.slow.stop()  # a drag, not a click
        super().mouseMoveEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.slow.stop()
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        """A bin's or folder's menu (it chosen first), or, on no row, what can be made."""
        self.menu(self.itemAt(e.pos()), e.globalPos())

    def menu(self, it, at):
        """The tree's menu at `at`: `it`'s (chosen first), or, with no row, the panel's."""
        self.slow.stop()
        o = self.owner
        if it is not None and not it.isSelected():
            self.clearSelection()
            it.setSelected(True)
            self.setCurrentItem(it)
        chosen = o.chosen()
        kinds = {o.objects[i]["kind"] for i in chosen if i in o.objects}
        if it is None or not chosen:
            m = M.Menu(o.ctx, "bins.tree", TX.tr("Bins"), help="panel/bins", parent=self, own=True)
        else:
            one = o.objects.get(chosen[0]) if len(chosen) == 1 else None
            heading = f"{'Bin' if one['kind'] == BIN else 'Folder'} · {name_of(one)}" if one else f"{len(chosen)} chosen"
            m = M.Menu(o.ctx, "bins.tree", heading, help="panel/bins", thing={"ids": chosen}, parent=self)
            if BIN in kinds:
                m.command("bins.open", TX.tr("Open"))
            hs = SH.holds(o.ctx._shell)
            h = hs.holder(one["id"]) if one and one["kind"] == BIN else None
            if h is not None:
                m.command("sharing.ask", TX.tr("Ask {user} for it", user=h.user), oid=one["id"])
                if h.stale:
                    m.command("sharing.take_over", TX.tr("Take over…"), oid=one["id"])
            elif one and one["kind"] == BIN and hs.state(one["id"]) is None:
                m.command("sharing.open_for_editing", TX.tr("Open for editing"), oid=one["id"])
            m.command("bins.rename", TX.tr("Rename"), why=None if one else TX.tr("choose one"))
            if one and one["kind"] == BIN:
                m.command("bins.ingest", TX.tr("Ingest files into it…"))
                m.command("playback.make_missing_proxies", TX.tr("Make missing proxies"), bin=one["id"])
            m.sep()
            if all(o.hidden.get(i) == "Hidden by you" for i in chosen):
                m.command("bins.unhide", TX.tr("Show in my view"))
            else:
                m.command("bins.hide", TX.tr("Hide from my view"))
            if BIN in kinds:
                mine = all(o.made_by_me(i) for i in chosen if o.objects.get(i, {}).get("kind") == BIN)
                ticked = all(o.view.get("bins", {}).get(str(i), {}).get("hidden_from_others") for i in chosen if o.objects.get(i, {}).get("kind") == BIN)
                m.command("bins.hide_from_others", TX.tr("Hide from others"), checked=ticked,
                          why=None if mine else TX.tr("only whoever made a bin can hide it from others"))
            m.sep()
        m.command("bins.new_bin", TX.tr("New bin"))
        m.command("bins.new_folder", TX.tr("New folder"))
        m.sep()
        m.command("bins.show_all", TX.tr("Show all bins"), checked=bool(o.view.get("show_all")))
        m.command("bins.hide_not_mine", TX.tr("Hide bins I didn't make"), checked=bool(o.view.get("not_mine")))
        m.command("bins.clear_came_back", why=None if any(x["props"].get(CAME_BACK) for x in o.objects.values()) else TX.tr("no bin is marked as brought back"))
        m.sep()
        m.command("bins.close_all", TX.tr("Close all bins"), why=None if open_bins(o.ctx._shell) else TX.tr("no bin is open"))
        m.command("shell.fold_bins", TX.tr("Fold the Bins list"), why=o.ctx._shell.fold_place(o.ctx._shell.group_of("bins"))[2] or None)
        if chosen and it is not None:
            m.sep()
            m.command("bins.delete", TX.tr("Delete (into the Trash)"))
        m.exec(at)

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, items):
        m = QtCore.QMimeData()
        m.setData(MIME, json.dumps([i.data(0, QtCore.Qt.ItemDataRole.UserRole) for i in items]).encode())
        return m

    def supportedDropActions(self):
        return QtCore.Qt.DropAction.MoveAction

    def bin_at(self, e):
        at = self.itemAt(e.position().toPoint())
        oid = at.data(0, QtCore.Qt.ItemDataRole.UserRole) if at is not None else None
        return oid if oid is not None and self.owner.objects[oid]["kind"] == BIN else None

    def dragEnterEvent(self, e):
        if takes(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        m = e.mimeData()
        if m.hasFormat(MIME) and not m.hasFormat(MEDIA_MIME):
            super().dragMoveEvent(e)  # the drop line among the rows
            e.acceptProposedAction()
        elif takes(m) and self.bin_at(e) is not None:  # files and media go into a bin
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        m = e.mimeData()
        if m.hasFormat(MEDIA_MIME) or (m.hasUrls() and not m.hasFormat(MIME)):
            oid = self.bin_at(e)
            if oid is None:
                return e.ignore()
            e.setDropAction(QtCore.Qt.DropAction.CopyAction)
            e.accept()
            host = self.owner.open_bin(oid)
            if host is not None:
                host.take(m)
            return
        if not m.hasFormat(MIME):
            return e.ignore()
        ids = json.loads(bytes(e.mimeData().data(MIME)).decode())
        at = self.itemAt(e.position().toPoint())
        folder = 0
        if at is not None and (oid := at.data(0, QtCore.Qt.ItemDataRole.UserRole)) in self.owner.objects:  # not the "bins hidden" row
            folder = oid if self.owner.objects[oid]["kind"] == FOLDER else self.owner.objects[oid]["props"].get(PARENT, 0)
        e.setDropAction(QtCore.Qt.DropAction.IgnoreAction)  # the engine moves them; the tree is read again
        e.accept()
        self.owner.move_into(ids, folder)


@registry.panel("bins", "Bins")
class Bins(registry.Panel):
    """The project's folders and bins. Double-click or Enter opens a bin as a tab."""

    # Ctrl+Shift+N is New sequence everywhere (in a Bin too); New folder is Ctrl+Shift+B
    # (so the key never means two things).
    keys = {"ctrl+n": "bins.new_bin", "ctrl+shift+b": "bins.new_folder", "ctrl+shift+n": "editbrain.new_sequence", "f2": "bins.rename",
            "delete": "bins.delete", "enter": "bins.open", "numenter": "bins.open"}

    def build(self):
        self.objects, self.items = {}, {}
        self.view, self.hidden = {}, {}
        self.tree = Tree(self)
        self.tree.itemDoubleClicked.connect(lambda item, _: self.open_item(item))
        self.tree.itemChanged.connect(self.renamed)
        self.tree.itemExpanded.connect(lambda item: self.keep_expanded(item, True))
        self.tree.itemCollapsed.connect(lambda item: self.keep_expanded(item, False))
        self.reload_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.reload_timer.timeout.connect(self.reload)
        self.filling = False
        self.tree.setItemDelegate(HoldMarks(self))
        hs = SH.holds(self.ctx._shell)
        hs.changed.connect(self.holds_changed)
        self.reload()
        return self.tree

    def header(self):
        """The header (docs/design-guide.md): Find a bin, New bin, New folder, Fold the list."""
        ctx = self.ctx
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(int(ctx.theme.size("space_1")))
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText(TX.tr("Find a bin"))
        self.find.setClearButtonEnabled(True)
        self.find.setFixedWidth(140)
        self.find.textChanged.connect(self.filter)
        h.addWidget(self.find)
        for name in ("bins.new_bin", "bins.new_folder"):
            h.addWidget(CT.IconButton(ctx, name, on_click=lambda n=name: self.ctx.run(n)))
        return w

    def more_menu(self, at):
        """⋯: the tree's own menu (what can be made, what shows)."""
        self.tree.menu(None, at)
        return True

    def filter(self, text=None):
        """Only the bins whose names have `text` in them (any case), with the folders
        they are in; everything when it is empty."""
        text = (self.find.text() if text is None and getattr(self, "find", None) is not None else text or "").strip().lower()

        def walk(it):
            here = text in it.text(0).lower() if text else True
            under = False
            for i in range(it.childCount()):
                under = walk(it.child(i)) or under
            it.setHidden(not (here or under))
            if text and under:
                it.setExpanded(True)
            return here or under
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def holds_changed(self):
        """Who holds what changed: the marks and tips drawn again."""
        try:
            self.marked = None
            self.mark_open()
            self.tree.viewport().update()
        except RuntimeError:  # the tree is gone (the panel closed)
            pass

    def close(self):
        try:
            SH.holds(self.ctx._shell).changed.disconnect(self.holds_changed)
        except (RuntimeError, TypeError):
            pass

    def on_event(self, event):
        if event.HasField("project"):
            self.reload_timer.start()

    def typing(self):
        """A name is being typed: the tree is not made again under it (that would lose
        it, and clearing an item being edited is not safe), only once it is done."""
        if self.tree.state() == QtWidgets.QAbstractItemView.State.EditingState:
            self.reload_timer.start(100)
            return True
        return False

    def editor(self):
        """The name being typed into, if one is."""
        return next((w for w in self.tree.viewport().findChildren(QtWidgets.QLineEdit) if w.isVisible()), None)

    def done_typing(self):
        ed = self.editor()
        if ed is not None:
            self.tree.commitData(ed)
            self.tree.closeEditor(ed, QtWidgets.QAbstractItemDelegate.EndEditHint.NoHint)

    def reload(self):
        if self.typing():
            return
        e = self.ctx.engine
        try:
            if not e.project(header=True).get("open"):
                self.objects, self.items = {}, {}
                self.tree.clear()
                return
            objects = {o["id"]: o for o in e.objects(kinds=[BIN, FOLDER]) if not o["props"].get(SCENE_OF)}
            self.view = e.bin_view()
        except Exception as ex:  # noqa: BLE001  (no project, or no engine)
            self.ctx.say(f"bins: {ex}")
            return
        # Hidden from this user's view: left out, unless all are shown (then marked).
        self.hidden = {int(k): v["why"] for k, v in self.view.get("bins", {}).items() if v.get("why")}
        if not self.view.get("show_all"):
            objects = {k: o for k, o in objects.items() if k not in self.hidden}
        self.objects = objects
        chosen = {i.data(0, QtCore.Qt.ItemDataRole.UserRole) for i in self.tree.selectedItems()}
        open_ = set(self.ctx.args.get("expanded", []))
        self.filling = True
        self.items = {}  # cleared with the tree: never touched again
        self.tree.clear()
        icon = self.tree.style().standardIcon
        S = QtWidgets.QStyle.StandardPixmap

        def order(oid):  # folders first, by name; the Trash last
            o = self.objects[oid]
            return (bool(o["props"].get(TRASH)), o["kind"] != FOLDER, name_of(o).lower())
        under = {}
        for oid, o in self.objects.items():
            parent = o["props"].get(PARENT, 0)
            under.setdefault(parent if parent in self.objects else 0, []).append(oid)
        # Made top down, each in its parent as it is made, so Qt owns every item from the
        # start (an item handed to a parent not yet in the tree can be freed twice).
        items, todo = {}, [(0, self.tree)]
        while todo:
            parent, into = todo.pop()
            for oid in sorted(under.get(parent, []), key=order):
                if oid in items:
                    continue
                o = self.objects[oid]
                it = QtWidgets.QTreeWidgetItem(into, [name_of(o)])
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, oid)
                its = icon(S.SP_TrashIcon if o["props"].get(TRASH) else S.SP_DirIcon if o["kind"] == FOLDER else S.SP_FileIcon)
                # A bin something was brought back into (Bring project back…): a dot on it.
                it.setIcon(0, dotted(its, self.ctx._shell.theme.color("in_use"), self.tree) if o["props"].get(CAME_BACK) else its)
                flags = it.flags() | QtCore.Qt.ItemFlag.ItemIsEditable | QtCore.Qt.ItemFlag.ItemIsDragEnabled
                if o["kind"] == FOLDER:
                    flags |= QtCore.Qt.ItemFlag.ItemIsDropEnabled
                if o["props"].get(TRASH):
                    flags &= ~(QtCore.Qt.ItemFlag.ItemIsEditable | QtCore.Qt.ItemFlag.ItemIsDragEnabled)
                it.setFlags(flags)
                items[oid] = it
                todo.append((oid, it))
        for oid, it in items.items():
            it.setExpanded(oid in open_)
            it.setSelected(oid in chosen)
        n = self.view.get("count", 0)
        if n:  # how many are hidden, at the foot, never chosen
            note = QtWidgets.QTreeWidgetItem(self.tree, [TX.trn("{n} bin hidden (Bin ▸ View ▸ Show all bins)", "{n} bins hidden (Bin ▸ View ▸ Show all bins)", n)])
            note.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            note.setToolTip(0, TX.tr("Bins you hid, bins someone else made (with Hide bins I didn't make on), and bins their makers hide from others. Show all bins shows them, dimmed."))
            f = note.font(0)
            f.setItalic(True)
            note.setFont(0, f)
        self.items = items
        self.filling = False
        self.marked = None
        self.mark_open()

    def mark_open(self):
        """Each bin open as a tab in bold, the one used last (where clips made from the
        Project media tab go) in the marks color too."""
        if self.filling:  # being made again: marked once it is
            return
        sh = self.ctx._shell
        last = sh.last_focused.get("bin")
        opened = frozenset(oid for oid in getattr(self, "items", {}) if f"bin-{oid}" in sh.widgets)
        now = (opened, last)
        if now == getattr(self, "marked", None):
            return
        self.marked = now
        self.filling = True
        for oid, it in self.items.items():
            if self.objects[oid]["kind"] != BIN:
                continue
            f = it.font(0)
            f.setBold(oid in opened)
            it.setFont(0, f)
            used = last == f"bin-{oid}" and oid in opened
            why = self.hidden.get(oid, "")
            it.setForeground(0, sh.theme.color("marks") if used else self.tree.palette().placeholderText() if why else self.tree.palette().text())
            tip = TX.tr("Open, used last: clips from the Project media tab go here") if used else TX.trc("a bin's state", "Open") if oid in opened else ""
            held = SH.holds(sh).tip(oid, name_of(self.objects[oid]))
            came = self.objects[oid]["props"].get(CAME_BACK) or {}
            back = TX.tr("Something was brought back into this bin ({when}, from {where})", when=came.get('at', ''), where=came.get('from') if 'from' in came else TX.tr("a travel copy")) if came else ""
            it.setToolTip(0, "\n".join(t for t in (why, held, back, tip) if t))
        for oid, it in self.items.items():  # folders hidden, shown dimmed
            if self.objects[oid]["kind"] == FOLDER and self.hidden.get(oid):
                it.setForeground(0, self.tree.palette().placeholderText())
                it.setToolTip(0, self.hidden[oid])
        self.filling = False

    def keep_expanded(self, item, on):
        if self.filling:
            return
        oid = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        kept = set(self.ctx.args.get("expanded", []))
        kept = kept | {oid} if on else kept - {oid}
        self.ctx.set_args(expanded=sorted(kept))

    def chosen(self):
        return [i.data(0, QtCore.Qt.ItemDataRole.UserRole) for i in self.tree.selectedItems()]

    def folder_here(self):
        """Where something new goes: the chosen folder, or the chosen bin's folder."""
        for oid in self.chosen():
            o = self.objects.get(oid)
            if o is not None and not o["props"].get(TRASH):
                return oid if o["kind"] == FOLDER else o["props"].get(PARENT, 0)
        return 0

    def make(self, kind, name):
        props = {NAME: name}
        folder = self.folder_here()
        if folder:
            props[PARENT] = folder
        if kind == BIN:
            props[CONTENTS] = []
        self.done_typing()  # the last one's name, kept as typed
        oid = self.ctx.engine.add_object(kind, props, label=TX.tr("New {kind}", kind=kind.split('.')[-1]))
        self.reload()
        it = self.item(oid)
        if it is not None:
            self.tree.setCurrentItem(it)
            self.tree.editItem(it)  # named at once, as Avid does
            QtCore.QTimer.singleShot(0, self.choose_name)
        return oid

    def choose_name(self):
        """The name open to type chosen whole, so what is typed replaces it. With the
        keys in another panel when the bin was made, they come to the tree after the name
        opened, which takes its choice off: typing then added to "Untitled bin"."""
        ed = next((c for c in self.tree.findChildren(QtWidgets.QLineEdit) if c.isVisible()), None)
        if ed is not None and not ed.isModified():
            ed.setFocus()
            ed.selectAll()

    def item(self, oid):
        it = QtWidgets.QTreeWidgetItemIterator(self.tree)
        while it.value() is not None:
            if it.value().data(0, QtCore.Qt.ItemDataRole.UserRole) == oid:
                return it.value()
            it += 1
        return None

    def untitled(self, base):
        names = {name_of(o) for o in self.objects.values()}
        if base not in names:
            return base
        n = 2
        while f"{base} {n}" in names:
            n += 1
        return f"{base} {n}"

    @registry.panel_action("bins.new_bin", "New bin")
    def new_bin(self):
        """A new bin in the chosen folder (else at the top), its name open to type. Its
        clips are the project's: a clip can be in several bins."""
        return self.make(BIN, self.untitled(TX.tr("Untitled bin")))

    @registry.panel_action("bins.new_folder", "New folder")
    def new_folder(self):
        """A new folder in the chosen folder (else at the top), its name open to type: to
        keep bins in."""
        return self.make(FOLDER, self.untitled(TX.tr("New folder")))

    @registry.panel_action("bins.rename", "Rename the chosen bin or folder")
    def rename(self):
        """Type a new name for the chosen bin or folder in place; Enter keeps it, Escape
        gives up."""
        # The current item if it is chosen, else the first chosen: after a reload the
        # current item is only the first row.
        it = self.tree.currentItem()
        chosen = self.tree.selectedItems()
        if it is None or not it.isSelected():
            it = chosen[0] if chosen else None
        if it is not None and it.flags() & QtCore.Qt.ItemFlag.ItemIsEditable:
            self.tree.setCurrentItem(it, 0, QtCore.QItemSelectionModel.SelectionFlag.NoUpdate)
            self.tree.editItem(it)

    def renamed(self, item, _col):
        if self.filling:
            return
        oid = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        name = item.text(0).strip()
        o = self.objects.get(oid)
        if o is None or not name or name == name_of(o):
            self.reload_timer.start()
            return
        try:
            self.ctx.engine.set_property(oid, NAME, name)
        except Exception as ex:  # noqa: BLE001  (gone meanwhile: undone, or by another client)
            self.ctx.say(f"{name}: {ex}")
            self.reload_timer.start()

    @registry.panel_action("bins.ingest", "Ingest files into the chosen bin")
    def ingest_into(self, paths=None):
        """Open the chosen bin and ingest files into it (asked for, or `paths`)."""
        bins = [i for i in self.chosen() if self.objects.get(i, {}).get("kind") == BIN]
        if len(bins) != 1:
            self.ctx.say(TX.tr("Choose one bin to ingest into"))
            return
        host = self.open_bin(bins[0])
        if host is not None:
            host.ingest(paths)

    @registry.panel_action("bins.open", "Open the chosen bins")
    def open_chosen(self):
        """Open each chosen bin as a tab beside the Bins panel (one already open comes
        forward)."""
        for oid in self.chosen():
            self.open_bin(oid)

    def open_item(self, item):
        oid = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if self.objects.get(oid, {}).get("kind") == BIN:
            self.open_bin(oid)
        else:
            item.setExpanded(not item.isExpanded())

    def open_bin(self, oid):
        o = self.objects.get(oid)
        if o is None or o["kind"] != BIN:
            return None
        return self.ctx.open_panel(f"bin-{oid}", "bin", name_of(o), bin=oid)

    def trash(self):
        """The project's Trash folder, or None while it has none."""
        return next((oid for oid, o in self.objects.items() if o["props"].get(TRASH)), None)

    def under(self, folder):
        """Every bin and folder inside a folder, at any depth."""
        out, todo = set(), [folder]
        while todo:
            f = todo.pop()
            for oid, o in self.objects.items():
                if o["props"].get(PARENT) == f and oid not in out:
                    out.add(oid)
                    todo.append(oid)
        return out

    def move_into(self, ids, folder):
        """Bins and folders into a folder (0: the top), as one undo step (the engine's
        MoveBins). A folder into itself or one inside it is refused, said in a tip; the
        Trash stays where it is."""
        ids = [i for i in ids if i in self.objects]
        if not ids:
            return
        try:
            self.ctx.engine.move_bins(ids, folder)
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(str(ex), self.tree)

    def made_by_me(self, oid):
        """Whether this user made bin `oid` (a bin from before bins recorded it: nobody)."""
        b = self.view.get("bins", {}).get(str(oid), {})
        return bool(b.get("made_by")) and b.get("made_by") == self.view.get("user")

    def set_view(self, **kw):
        try:
            self.ctx.engine.set_bin_view(**kw)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"bins: {ex}")
            return False
        self.reload()
        return True

    @registry.panel_action("bins.show_all", "Show all bins")
    def show_all(self):
        """Every bin shown, the ones hidden from your view too, dimmed, each with a tip
        saying why it's hidden; again to hide them again. Your view, kept under your name
        in the project, so it follows you to every machine."""
        on = not self.view.get("show_all")
        if self.set_view(show_all=on):
            self.ctx.say(TX.tr("All bins shown: hidden ones dimmed") if on else TX.tr("Hidden bins hidden again"))

    @registry.panel_action("bins.clear_came_back", "Clear the brought-back marks")
    def clear_came_back(self):
        """The dot taken off every bin Bring project back… marked as having had something
        brought into it: one undo step. The bins and what is in them are not changed."""
        e = self.ctx.engine
        marked = [oid for oid, o in self.objects.items() if o["props"].get(CAME_BACK)]
        if not marked:
            return self.ctx.say(TX.tr("No bin is marked as brought back"))
        e.set_properties([(oid, CAME_BACK, None) for oid in marked], label=TX.tr("clear brought-back marks"))
        self.ctx.say(TX.trn("{n} bin no longer marked as brought back", "{n} bins no longer marked as brought back", len(marked)))

    @registry.panel_action("bins.hide_not_mine", "Hide bins I didn't make")
    def hide_not_mine(self):
        """Bins someone else made left out of your view (bins from before bins recorded
        who made them are everyone's, so they stay); again to show them. Your view only."""
        on = not self.view.get("not_mine")
        if self.set_view(not_mine=on):
            self.ctx.say(TX.tr("Bins you didn't make hidden") if on else TX.tr("Bins you didn't make shown"))

    @registry.panel_action("bins.hide", "Hide from my view")
    def hide(self):
        """The chosen bins and folders (a folder with everything in it) left out of your
        view. Their clips still play in sequences, and match frame still finds them.
        Show all bins shows them, and Show in my view brings them back."""
        ids = [i for i in self.chosen() if not self.objects.get(i, {}).get("props", {}).get(TRASH)]
        if not ids:
            self.ctx.tip(TX.tr("Choose a bin or folder to hide"), self.tree)
            return
        if self.set_view(hide=ids):
            self.ctx.say(TX.tr("{count} hidden from your view", count=len(ids)) if self.view.get("show_all") else TX.tr("{count} hidden from your view (Bin ▸ View ▸ Show all bins shows them)", count=len(ids)))

    @registry.panel_action("bins.unhide", "Show in my view")
    def unhide(self):
        """The chosen bins and folders you hid, back in your view."""
        ids = [i for i in self.chosen() if self.hidden.get(i) == "Hidden by you"]
        if not ids:
            self.ctx.tip(TX.tr("Choose a bin you hid (Show all bins shows them)"), self.tree)
            return
        if self.set_view(unhide=ids):
            self.ctx.say(TX.tr("{count} back in your view", count=len(ids)))

    @registry.panel_action("bins.hide_from_others", "Hide from others")
    def hide_from_others(self):
        """The chosen bins you made hidden from everyone else, or shown to them again if
        they are. It isn't private: anyone who shows all bins sees it and works in it as
        usual. One undo step."""
        ids = [i for i in self.chosen() if self.objects.get(i, {}).get("kind") == BIN]
        if not ids:
            self.ctx.tip(TX.tr("Choose a bin you made"), self.tree)
            return
        on = not all(self.view.get("bins", {}).get(str(i), {}).get("hidden_from_others") for i in ids)
        try:
            self.ctx.engine.hide_from_others(ids, on)
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(str(ex), self.tree)
            return
        self.reload()
        self.ctx.say(TX.tr("{count} hidden from others", count=len(ids)) if on else TX.tr("{count} shown to others again", count=len(ids)))

    @registry.panel_action("bins.delete", "Delete the chosen bins and folders (into the Trash)")
    def delete(self):
        """Delete the chosen bins and folders, after asking; a folder's bins go with it.
        They go into the project's Trash, and Ctrl+Z brings them back. The clips in them
        stay in the project."""
        ids = [i for i in self.chosen() if not self.objects.get(i, {}).get("props", {}).get(TRASH)]
        if not ids:
            return
        inside = sum(len(self.under(i)) for i in ids if self.objects[i]["kind"] == FOLDER)
        if len(ids) == 1:
            name = name_of(self.objects[ids[0]])
            text = TX.tr("Delete {name}? ({inside} inside go with it.)\n\nThey go into the Trash; Ctrl+Z brings them back.", name=name, inside=inside) if inside else \
                TX.tr("Delete {name}?\n\nThey go into the Trash; Ctrl+Z brings them back.", name=name)
        else:
            text = TX.tr("Delete these {count} bins and folders? ({inside} inside go with them.)\n\nThey go into the Trash; Ctrl+Z brings them back.", count=len(ids), inside=inside) if inside else \
                TX.tr("Delete these {count} bins and folders?\n\nThey go into the Trash; Ctrl+Z brings them back.", count=len(ids))
        if self.ctx.ask(text, {"delete": TX.tr("Delete")}) != "delete":
            return
        self.ctx.engine.move_bins(ids, trash=True)
        self.ctx.say(TX.tr("{count} moved to the Trash (Ctrl+Z puts them back)", count=len(ids)) if len(ids) > 1 else TX.tr("{count} moved to the Trash (Ctrl+Z puts it back)", count=len(ids)))


# A bin, as frames.

def colour_of(r, default=DEFAULT_CLIP_COLOUR, kept=None):
    """The color a bin row shows (QColor), or None: its own, else for a clip the color
    clips start with; "none" none. A sequence kept as it was in a travel copy shows
    `kept` (the theme's note color)."""
    if kept is not None and r["kind"] == "sequence" and r["props"].get(KEPT):
        return QtGui.QColor(kept)
    own = r["props"].get(COLOR)
    if own == NO_COLOUR:
        return None
    if isinstance(own, str) and QtGui.QColor.isValidColorName(own):
        return QtGui.QColor(own)
    return QtGui.QColor(default) if r["kind"] in CLIPS and default else None


def clip_colour_pref(engine):
    v = engine.preferences(CLIP_COLOUR).get(CLIP_COLOUR)
    return v if isinstance(v, str) and QtGui.QColor.isValidColorName(v) else DEFAULT_CLIP_COLOUR


def map_pref(engine):
    v = engine.preferences(MAP).get(MAP)
    v = v if isinstance(v, dict) else {}
    return {"on": bool(v.get("on", False)), "corner": v.get("corner") if v.get("corner") in ("br", "bl", "tr", "tl") else "br",
            "width": max(MAP_WIDTH[0], min(MAP_WIDTH[1], int(v.get("width") or MAP_WIDTH[2])))}


class BinMap(QtWidgets.QWidget):
    """The whole of a bin's frames in small, over a corner of the frame view: each frame
    a block (its color, stacks in the stack color, chosen ones in the selected
    color), the part in view a rectangle. Click or drag in it to look elsewhere; drag
    its free corner to size it; drag its edge to another corner, where it sticks."""

    EDGE = 7  # the band around it that moves it
    PICTURE_W = 12  # a tile at least this wide shows its clip's picture

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.drag = None  # ("look",) | ("size", start pos, start width) | ("move",)
        self.setMouseTracking(True)
        self.hide()

    def pref(self):
        return map_pref(self.view.owner.ctx.engine)

    def place(self):
        """Its size and corner, from the preference; its height from the bin's shape."""
        self.resize_to(self.pref()["width"])
        self.raise_()

    def world(self):
        """The arrangement's whole extent, in content pixels."""
        v = self.view
        rs = list(v.rects().values())
        vp = v.viewport().size()
        return QtCore.QRectF(0, 0, max(max((r.right() for r in rs), default=0) + v.gap() * 2, v.offset().x() + vp.width()),
                             max(max((r.bottom() for r in rs), default=0) + v.gap() * 2, v.offset().y() + vp.height()))

    def inner(self):
        return QtCore.QRectF(self.rect()).adjusted(self.EDGE, self.EDGE, -self.EDGE, -self.EDGE)

    def scale(self):
        """Content pixels to map pixels: (factor, origin in the map)."""
        wd, inn = self.world(), self.inner()
        k = min(inn.width() / wd.width(), inn.height() / wd.height())
        return k, QtCore.QPointF(inn.x() + (inn.width() - wd.width() * k) / 2, inn.y() + (inn.height() - wd.height() * k) / 2)

    def paintEvent(self, e):
        v = self.view
        t = v.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(t.color("edge"), 1))
        p.setBrush(t.color("window", 235))
        p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        k, o = self.scale()
        chosen = set(v.owner.chosen())
        for rid, rr in v.rects().items():
            r = v.owner.by_id.get(rid)
            if r is None:
                continue
            box = QtCore.QRectF(o.x() + rr.x() * k, o.y() + rr.y() * k, max(2.0, rr.width() * k), max(2.0, rr.height() * k))
            s = v.top_of(rid)
            inside = s and chosen & set(s["ids"])
            colour = colour_of(r, v.owner.default_colour, v.owner.ctx.theme.color("info"))
            img = v.mini.get(rid) if box.width() >= self.PICTURE_W else None
            on = rid in chosen or inside
            if img is None:  # too small to make out, or not had yet: a block
                fill = colour or t.color("clip_video" if r["kind"] == "sequence" else "text_dim")
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("selected") if on else fill)
                p.drawRoundedRect(box, 1.5, 1.5) if not s else p.drawRoundedRect(box, 3, 3)
            else:  # its picture, outlined in its color (chosen: bright)
                p.fillRect(box, QtGui.QColor("black"))
                sz = img.size().scaled(box.size().toSize(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
                p.drawImage(QtCore.QRectF(box.x() + (box.width() - sz.width()) / 2, box.y() + (box.height() - sz.height()) / 2, sz.width(), sz.height()), img)
                if on or colour is not None:  # crisp, on whole pixels: a soft line this thin is lost
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
                    edge = box.toAlignedRect()
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(t.color("selected") if on else colour)
                    w = 2
                    for strip in (QtCore.QRect(edge.x(), edge.y(), edge.width(), w), QtCore.QRect(edge.x(), edge.bottom() - w + 1, edge.width(), w),
                                  QtCore.QRect(edge.x(), edge.y(), w, edge.height()), QtCore.QRect(edge.right() - w + 1, edge.y(), w, edge.height())):
                        p.drawRect(strip)
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if s:
                p.setPen(QtGui.QPen(t.color("stack"), 1.5))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(box.adjusted(-1, -1, 1, 1), 3, 3)
        sh = v.shown()
        look = QtCore.QRectF(o.x() + sh.x() * k, o.y() + sh.y() * k, sh.width() * k, sh.height() * k)
        p.setPen(QtGui.QPen(t.color("focus"), 1.5))
        p.setBrush(t.color("focus", 40))
        p.drawRect(look)
        # The corner that sizes it: the one away from the corner it sticks to.
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_dim"))
        p.drawPolygon(self.grip())

    def grip(self):
        r = QtCore.QRectF(self.rect())
        corner = self.pref()["corner"]
        x = r.left() + 1 if corner[1] == "r" else r.right() - 1
        y = r.top() + 1 if corner[0] == "b" else r.bottom() - 1
        dx = 9 if corner[1] == "r" else -9
        dy = 9 if corner[0] == "b" else -9
        return QtGui.QPolygonF([QtCore.QPointF(x, y), QtCore.QPointF(x + dx, y), QtCore.QPointF(x, y + dy)])

    def look_at(self, pos):
        """Center the view on the content point under map point `pos`."""
        k, o = self.scale()
        v = self.view
        c = (QtCore.QPointF(pos) - o) / k
        vp = v.viewport().size()
        v.horizontalScrollBar().setValue(int(c.x() - vp.width() / 2))
        v.verticalScrollBar().setValue(int(c.y() - vp.height() / 2))

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        pos = e.position()
        if self.grip().boundingRect().adjusted(-4, -4, 4, 4).contains(pos):
            self.drag = ("size", e.globalPosition(), self.width())
        elif not self.inner().contains(pos):
            self.drag = ("move",)
        else:
            self.drag = ("look",)
            self.look_at(pos)
        e.accept()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.drag is None:
            grip = self.grip().boundingRect().adjusted(-4, -4, 4, 4).contains(pos)
            corner = self.pref()["corner"]
            diag = QtCore.Qt.CursorShape.SizeFDiagCursor if (corner in ("br", "tl")) else QtCore.Qt.CursorShape.SizeBDiagCursor
            self.setCursor(diag if grip else QtCore.Qt.CursorShape.SizeAllCursor if not self.inner().contains(pos) else QtCore.Qt.CursorShape.PointingHandCursor)
            return
        if self.drag[0] == "look":
            self.look_at(pos)
        elif self.drag[0] == "size":
            dx = e.globalPosition().x() - self.drag[1].x()
            w = self.drag[2] + (-dx if self.pref()["corner"][1] == "r" else dx)
            self.resize_to(w)
        e.accept()

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if d and d[0] == "move":
            vp = self.view.viewport().geometry()
            at = self.view.mapFromGlobal(e.globalPosition().toPoint())
            corner = ("t" if at.y() < vp.center().y() else "b") + ("l" if at.x() < vp.center().x() else "r")
            self.keep(corner=corner)
        elif d and d[0] == "size":
            self.keep(width=self.width())
        e.accept()

    def resize_to(self, w):
        """Sized as dragged, shown at once; kept when let go."""
        w = int(max(MAP_WIDTH[0], min(MAP_WIDTH[1], w)))
        pr = self.pref()
        vp = self.view.viewport().geometry()
        w = min(w, max(60, vp.width() - 16))
        # As tall as the bin's shape asks, from half its width to one and a half times.
        wd = self.world()
        h = max(40, min(int(w * max(0.5, min(1.5, wd.height() / max(1.0, wd.width())))), vp.height() - 16))
        x = vp.left() + 6 if pr["corner"][1] == "l" else vp.right() - w - 5
        y = vp.top() + 6 if pr["corner"][0] == "t" else vp.bottom() - h - 5
        self.setGeometry(x, y, w, h)

    def keep(self, **change):
        e = self.view.owner.ctx.engine
        v = dict(e.preferences(MAP).get(MAP) or {})
        v.update(change)
        e.set_preference(MAP, v)


class FrameView(QtWidgets.QAbstractScrollArea):
    """The bin's clips and sequences as frames placed freely: dragged frames snap edge
    to edge leaving the set gap (N held while dragging places freely, as the timeline's
    N turns its snapping the other way); several move together; a frame's corner,
    dragged, sizes that frame alone; a frame dropped on another stacks them. Places are
    kept in the bin's view in frame widths, so the size slider scales the whole
    arrangement. The selection is the list's.

    A stack shows its top frame and how many it holds. Opened (its count clicked, a
    double-click, Enter), its frames lie over its neighbors, to choose from, reorder or
    drag out; it closes once one is chosen, showing how many of its frames are."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.label_h = LABEL_H
        self.thumbs = collections.OrderedDict()  # (clip, width) -> QImage, the last shown last; no more than THUMBS_MOST bytes
        self.thumbs_bytes = 0
        self.latest = {}  # clip -> its picture last had, at any width (shown while a sharper one comes)
        self.errors = {}  # clip -> why it has no picture
        self.map = BinMap(self)
        self.n_held = False
        self.drag = None
        self.band = None
        self.open = None  # the top of the stack open, if one is
        self.open_rects = {}  # its frames, where they lie while open
        self.board_rect = None  # where the open stack's billboard is drawn, if it has one
        self.spread = QtCore.QRectF()
        self.place_near = None  # where frames let out of a stack go: near it
        self.editor = None
        self.picked = None  # the frame last chosen from inside a stack: Enter loads it
        self.held_open = None  # (frame, kind): what of a frame's contents is open, if any
        self.item_rects = {}  # its items, annotation id -> where
        self.chosen_items = []
        self.images = {}  # project file id -> QImage, for images a clip holds
        self.mini = {}  # clip id -> its picture at the map's size (every frame's, not just those in view)
        self.mini_poll = QtCore.QTimer(singleShot=True, interval=300)
        self.mini_poll.timeout.connect(self.fetch_mini)
        self.closing = QtCore.QTimer(singleShot=True)  # a stack closes after a click in it, unless it was a double-click's first
        self.closing.timeout.connect(self.close_stack)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.poll = QtCore.QTimer(interval=100)
        self.poll_failing = False  # the engine didn't answer the last ask for pictures
        self.poll.timeout.connect(self.fetch)

    # Where things are.

    def W(self):
        return int(self.owner.view.get(FRAME_WIDTH) or 160)

    def gap(self):
        return int(self.owner.gap)

    def changeEvent(self, e):
        if e.type() == QtCore.QEvent.Type.FontChange:  # the bins' text size
            self.label_h = max(LABEL_H, self.fontMetrics().height() + 4)
            self.viewport().update()
        super().changeEvent(e)

    def size_of(self, rid):
        w = self.W() * float((self.owner.view.get(SIZES) or {}).get(str(rid), 1.0))
        return w, w * 9 / 16 + self.label_h

    def rect_of(self, rid, places=None):
        p = (places or self.owner.places).get(str(rid))
        if p is None:
            return None
        w, h = self.size_of(rid)
        return QtCore.QRectF(p[0] * self.W(), p[1] * self.W(), w, h)

    def own_frames(self):
        """What has a frame of its own: everything but the frames under a stack's top."""
        so = self.owner.stack_of
        return [r["id"] for r in self.owner.model.rows if r["id"] not in so or so[r["id"]]["ids"][0] == r["id"]]

    def rects(self, places=None):
        out = {}
        for i in self.own_frames():
            r = self.rect_of(i, places)
            if r is not None:
                out[i] = r
        return out

    def offset(self):
        return QtCore.QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def shown(self):
        return QtCore.QRectF(self.offset(), QtCore.QSizeF(self.viewport().size()))

    def at(self, pos):
        """The frame under a viewport point (in an open stack, else the topmost), or None."""
        p = QtCore.QPointF(pos) + self.offset()
        if self.held_open is not None and self.spread.contains(p):
            return None
        if self.open is not None and self.spread.contains(p):
            return next((i for i, r in self.open_rects.items() if r.contains(p)), None)
        hit = None
        for rid, r in self.rects().items():
            if r.contains(p):
                hit = rid
        return hit

    def corner(self, rid, pos):
        r = self.rect_of(rid)
        p = QtCore.QPointF(pos) + self.offset()
        return r is not None and rid in self.owner.chosen() and abs(p.x() - r.right()) < 10 and abs(p.y() - r.bottom()) < 10

    def alpha_badge(self, p, rr):
        """A clip with its own alpha: a small checkerboard in its frame's top-left corner."""
        b = QtCore.QRectF(rr.x() + 4, rr.y() + 4, 12, 12)
        p.fillRect(b, QtGui.QColor(235, 235, 235))
        h = b.width() / 2
        for dx, dy in ((0, 0), (h, h)):
            p.fillRect(QtCore.QRectF(b.x() + dx, b.y() + dy, h, h), QtGui.QColor(120, 120, 120))
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 170), 1))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(b)

    def script_badge(self, p, rr, app, after_alpha):
        """A shot's version that has the script that made it: the app's name, small, in
        its frame's top-left corner (after the alpha mark if it has one)."""
        self.text_badge(p, rr, {"nuke": "Nuke", "fusion": "Fusion"}.get(app, "Script"), after_alpha)

    def text_badge(self, p, rr, text, after_alpha):
        """A word or two, small, in a frame's top-left corner: what kind of thing it is
        (a multicam and its angles, the app whose script made a shot's version)."""
        t = self.owner.ctx.theme
        w = p.fontMetrics().horizontalAdvance(text) + 10
        b = QtCore.QRectF(rr.x() + (20 if after_alpha else 4), rr.y() + 3, w, 16)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 170))
        p.drawRoundedRect(b, 7, 7)
        p.setPen(t.color("text_bright"))
        p.drawText(b, QtCore.Qt.AlignmentFlag.AlignCenter, text)

    def badge(self, rr):
        """Where a stack's count is drawn on its top frame."""
        return QtCore.QRectF(rr.right() - 34, rr.y() + 3, 31, 16)

    def top_of(self, rid):
        """The stack `rid` is the top of, or None."""
        s = self.owner.stack_of.get(rid)
        return s if s is not None and s["ids"][0] == rid else None

    def grid(self, anchor, keys, header=0):
        """Frame-sized slots for `keys` in rows over the neighbors from `anchor`, within
        the width shown: (the whole, {key: slot})."""
        W, g = self.W(), self.gap()
        w, h = W, W * 9 / 16 + self.label_h
        vis = self.shown()
        n = len(keys)
        across = max(1, min(n, int((vis.width() - 2 * g) // (w + g))))
        down = -(-n // across)
        pw, ph = across * (w + g) + g, down * (h + g) + g + header
        x = max(0.0, min(anchor.x() - g, vis.right() - pw))
        y = max(0.0, anchor.y() - g)
        return QtCore.QRectF(x, y, pw, ph), {i: QtCore.QRectF(x + g + (k % across) * (w + g), y + header + g + (k // across) * (h + g), w, h)
                                            for k, i in enumerate(keys)}

    def layout_open(self):
        """The open stack's frames, or the open contents of a frame, over its neighbors."""
        self.open_rects, self.item_rects = {}, {}
        self.board_rect = None
        if self.held_open is not None:
            rid, kind = self.held_open
            items = self.owner.by_id.get(rid, {}).get("held", {}).get(kind) or []
            so = self.owner.stack_of.get(rid)
            anchor = self.rect_of(so["ids"][0] if so else rid)
            if not items or anchor is None:
                self.held_open, self.chosen_items = None, []
                self.spread = QtCore.QRectF()
                return
            self.spread, self.item_rects = self.grid(anchor, [a["id"] for a in items], HEADER_H)
            return
        s = self.top_of(self.open) if self.open is not None else None
        top = self.rect_of(self.open) if s is not None else None
        if top is None:
            self.open = None
            self.spread = QtCore.QRectF()
            return
        # Its billboard first in the row, as its heading: not a clip, so never chosen.
        self.spread, self.open_rects = self.grid(top, (["board"] if BB.of(s) else []) + s["ids"])
        self.board_rect = self.open_rects.pop("board", None)

    def open_held(self, rid, kind):
        """A frame's notes, documents, images (or other contents) over its neighbors."""
        self.open = None
        self.closing.stop()
        self.held_open, self.chosen_items = (rid, kind), []
        self.layout_open()
        self.update_extent()
        self.viewport().update()
        return self.held_open is not None

    def close_held(self):
        if self.held_open is None:
            return False
        self.held_open, self.chosen_items = None, []
        self.layout_open()
        self.update_extent()
        self.viewport().update()
        return True

    def icon_rects(self, r, rr):
        """Where the icons of what a clip holds go: along the bottom of its picture, one
        for each kind it holds."""
        out = []
        x, y = rr.x() + 3, rr.bottom() - self.label_h - 5 - ICON
        for kind in [k for k, _ in HELD] + [OTHER]:
            if r.get("held", {}).get(kind):
                out.append((kind, QtCore.QRectF(x, y, ICON, ICON)))
                x += ICON + 4
        return out

    def icon_at(self, p):
        """(frame, kind) of the icon at content point `p`, or None."""
        rects = self.open_rects if self.open is not None and self.spread.contains(p) else self.rects()
        for rid, rr in rects.items():
            for kind, ir in self.icon_rects(self.owner.by_id[rid], rr):
                if ir.adjusted(-2, -6, 6, 2).contains(p):
                    return rid, kind
        return None

    def item_at(self, p):
        return next((i for i, r in self.item_rects.items() if r.contains(p)), None)

    def contextMenuEvent(self, e):
        rid = self.at(e.pos())
        if rid is not None:
            self.owner.clip_menu(e.globalPos(), rid)
        else:
            self.owner.empty_menu(e.globalPos())

    def item(self, aid):
        if self.held_open is None:
            return None
        rid, kind = self.held_open
        return next((a for a in self.owner.by_id.get(rid, {}).get("held", {}).get(kind) or [] if a["id"] == aid), None)

    def image(self, fid):
        """An image held in the project, made small enough to show; None if unreadable."""
        if fid not in self.images:
            try:
                _, data = self.owner.ctx.engine.file(int(fid))
                img = QtGui.QImage.fromData(data)
                self.images[fid] = None if img.isNull() else img.scaledToWidth(min(img.width(), 640), QtCore.Qt.TransformationMode.SmoothTransformation)
            except Exception:  # noqa: BLE001
                self.images[fid] = None
        return self.images[fid]

    def open_stack(self, top):
        if self.top_of(top) is None:
            return False
        self.held_open, self.chosen_items = None, []
        self.open = top
        self.layout_open()
        self.update_extent()
        self.fetch()
        self.viewport().update()
        return True

    def close_stack(self):
        self.closing.stop()
        if self.open is None:
            return False
        self.open = None
        self.layout_open()
        self.update_extent()
        self.viewport().update()
        return True

    def place_new(self):
        """Frames with no place go to the next free places in reading order across the
        width shown (from near a stack just let go of, if one was); kept in the bin's
        view."""
        rows = self.own_frames()
        places = dict(self.owner.places)
        new = [i for i in rows if str(i) not in places]
        near, self.place_near = self.place_near, None
        if not new:
            return
        W, g = self.W(), self.gap()
        sw, sh = W + g, W * 9 / 16 + self.label_h + g
        across = max(1, int((self.viewport().width() - g) // sw))
        taken = [self.rect_of(i, places) for i in rows if str(i) in places]
        slot = 0
        if near is not None:
            slot = max(0, int((near.y() - g) // sh)) * across + min(across - 1, max(0, int((near.x() - g) // sw)))
        for rid in new:
            while True:
                c, row = slot % across, slot // across
                slot += 1
                w, h = self.size_of(rid)
                cand = QtCore.QRectF(g + c * sw, g + row * sh, w, h)
                if not any(t.intersects(cand) for t in taken):
                    break
            places[str(rid)] = [cand.x() / W, cand.y() / W]
            taken.append(cand)
        self.owner.places = places
        self.owner.set_view(PLACES, places)

    def update_extent(self):
        if self.map.isVisible() and self.map.drag is None:
            self.map.place()
        rs = list(self.rects().values()) + ([self.spread] if self.open is not None or self.held_open is not None else [])
        right = max((r.right() for r in rs), default=0) + self.gap() * 4
        bottom = max((r.bottom() for r in rs), default=0) + self.gap() * 4
        vp = self.viewport().size()
        self.horizontalScrollBar().setRange(0, max(0, int(right - vp.width())))
        self.verticalScrollBar().setRange(0, max(0, int(bottom - vp.height())))
        self.horizontalScrollBar().setPageStep(vp.width())
        self.verticalScrollBar().setPageStep(vp.height())

    def refresh(self):
        self.place_new()
        self.layout_open()
        self.update_extent()
        self.fetch()
        self.fetch_mini()
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.layout_open()
        self.update_extent()
        if self.map.isVisible():
            self.map.place()
        # More frames are in view now: theirs asked for (the first asking, at start, is
        # made before the window has its size, and saw only a corner of the bin).
        self.fetch()

    def scrollContentsBy(self, dx, dy):
        self.layout_open()
        self.viewport().update()
        self.fetch()
        self.map.update()

    def show_map(self):
        """The bin map shown or not, in its corner, as the preference says."""
        on = self.map.pref()["on"]
        self.owner.map_action.setChecked(on)
        self.owner.map_button.setChecked(on)
        if on:
            self.map.place()
        self.map.setVisible(on)
        self.map.update()
        if on:
            self.fetch_mini()

    MINI_W = 64  # the map's pictures are kept this wide, pixels

    def fetch_mini(self):
        """The map's pictures: every clip's, asked for once at the smallest size and kept
        small; asked again while any are being made."""
        if not self.map.isVisible():
            return
        want = [rid for rid in self.rects() if rid not in self.mini and rid not in self.errors
                and self.owner.by_id.get(rid, {}).get("kind") in CLIPS]
        for rid in list(want):  # one had at a larger size already: shrunk
            img = self.latest.get(rid)
            if img is not None:
                self.mini[rid] = img.scaledToWidth(self.MINI_W, QtCore.Qt.TransformationMode.SmoothTransformation)
                want.remove(rid)
        pending = False
        for k in range(0, len(want), 100):
            try:
                got = self.owner.ctx.engine.thumbnails(want[k:k + 100], width=160)
            except Exception:  # noqa: BLE001  (asked again in a moment, as the pictures are)
                self.mini_poll.start()
                return
            for g in got:
                if g["pending"]:
                    pending = True
                elif not g["error"]:
                    img = QtGui.QImage(g["rgb"], g["width"], g["height"], g["width"] * 3, QtGui.QImage.Format.Format_RGB888)
                    self.mini[g["clip"]] = img.scaledToWidth(self.MINI_W, QtCore.Qt.TransformationMode.SmoothTransformation)
        self.map.update()
        if pending:
            self.mini_poll.start()

    # Pictures.

    def tier(self, width):
        need = width * self.devicePixelRatioF()
        return 160 if need <= 160 else 320 if need <= 320 else 640

    def forget(self, clip, keep_shown=False):
        """Ask for `clip`'s picture again (with `keep_shown`, the one shown stays until
        the new one comes: a sequence edited)."""
        for k in [k for k in self.thumbs if k[0] == clip]:
            self.thumbs_bytes -= self.thumbs.pop(k).sizeInBytes()
        self.mini.pop(clip, None)
        self.errors.pop(clip, None)
        if not keep_shown:
            self.latest.pop(clip, None)
        self.fetch()

    def fetch(self):
        """Ask for the pictures of the clips in view not had yet; ask again while any are
        being made."""
        if not self.isVisible():
            self.poll.stop()
            return
        shown = self.shown()
        by_tier = {}
        rects = self.rects()
        boards = {BB.clip_of(st): rects[st["ids"][0]] for st in self.owner.stacks if BB.clip_of(st) is not None and st["ids"][0] in rects}
        for rid, rr in {**boards, **rects, **self.open_rects}.items():
            r = self.owner.by_id.get(rid)
            if r is None or r["kind"] not in (*CLIPS, "sequence") or not rr.intersects(shown) or rid in self.errors:
                continue
            t = self.tier(rr.width())
            if self.thumbs.get((rid, t)) is None:
                by_tier.setdefault(t, []).append(rid)
        pending = False
        for t, ids in by_tier.items():
            try:
                got = self.owner.ctx.engine.thumbnails(ids, width=t)
            except Exception as ex:  # noqa: BLE001
                # The engine didn't answer (just started, or busy ingesting): asked again in
                # a moment rather than never, which left pictures missing until the bin was
                # redrawn some other way. Said once, not each time.
                if not self.poll_failing:
                    self.owner.ctx.say(TX.tr("bin pictures: {problem} (asking again)", problem=ex))
                self.poll_failing = True
                self.poll.start(1000)
                return
            for g in got:
                if g["pending"]:
                    pending = True
                elif g["error"]:
                    self.errors[g["clip"]] = g["error"]
                else:
                    img = QtGui.QImage(g["rgb"], g["width"], g["height"], g["width"] * 3, QtGui.QImage.Format.Format_RGB888).copy()
                    self.keep_thumb(g["clip"], t, img)
        self.poll_failing = False
        self.viewport().update()
        if pending:
            self.poll.start(100)
        else:
            self.poll.stop()

    THUMBS_MOST = 256 << 20  # the pictures kept, bytes: past it, those shown longest ago go

    def keep_thumb(self, clip, tier, img):
        """A clip's picture kept; the ones shown longest ago dropped past THUMBS_MOST (a
        bin of thousands scrolled through at the largest size kept every one)."""
        old = self.thumbs.pop((clip, tier), None)
        if old is not None:
            self.thumbs_bytes -= old.sizeInBytes()
        self.thumbs[(clip, tier)] = img
        self.thumbs_bytes += img.sizeInBytes()
        self.latest[clip] = img
        while self.thumbs_bytes > self.THUMBS_MOST and len(self.thumbs) > 1:
            (c, _), gone = self.thumbs.popitem(last=False)
            self.thumbs_bytes -= gone.sizeInBytes()
            if self.latest.get(c) is gone:
                del self.latest[c]

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    # Drawing.

    def draw_frame(self, p, r, rr, label, chosen):
        t = self.owner.ctx.theme
        pic = QtCore.QRectF(rr.x(), rr.y(), rr.width(), rr.height() - self.label_h)
        p.fillRect(pic, QtGui.QColor("black"))
        key = (r["id"], self.tier(rr.width()))
        img = self.thumbs.get(key)
        if img is not None:
            self.thumbs.move_to_end(key)  # shown now: the last to go
        else:
            img = self.latest.get(r["id"])
        if img is not None:
            s = img.size().scaled(pic.size().toSize(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
            p.drawImage(QtCore.QRectF(pic.x() + (pic.width() - s.width()) / 2, pic.y() + (pic.height() - s.height()) / 2, s.width(), s.height()), img)
        elif r["kind"] not in CLIPS or r["id"] in self.errors:
            p.setPen(t.color("text_dim"))
            above = pic.adjusted(0, 0, 0, -self.map_height(pic)) if r["kind"] == "sequence" else pic
            p.drawText(above, QtCore.Qt.AlignmentFlag.AlignCenter, "sequence" if r["kind"] not in CLIPS else "offline" if "offline" in self.errors[r["id"]] else TX.tr("no picture"))
        else:
            self.draw_coming(p, r, pic, label)
        if r["kind"] == "sequence":
            self.draw_sequence_map(p, r, pic)
        colour = colour_of(r, self.owner.default_colour, self.owner.ctx.theme.color("info"))
        if colour is not None:  # its color, round its picture
            pen = QtGui.QPen(colour, OUTLINE)
            pen.setJoinStyle(QtCore.Qt.PenJoinStyle.MiterJoin)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(pic.adjusted(OUTLINE / 2, OUTLINE / 2, -OUTLINE / 2, -OUTLINE / 2))
        font = p.font()
        small = QtGui.QFont(font)
        small.setPointSizeF(font.pointSizeF() * 0.75)
        for kind, ir in self.icon_rects(r, rr):
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 170))
            p.drawRoundedRect(ir, 3, 3)
            draw_icon(p, kind, ir, t.color("text_bright"))
            n = len(r["held"][kind])
            b = QtCore.QRectF(ir.right() - 6, ir.top() - 6, 12 if n < 10 else 16, 12)  # how many
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("highlight"))
            p.drawRoundedRect(b, 6, 6)
            p.setFont(small)
            p.setPen(t.color("text_bright"))
            p.drawText(b, QtCore.Qt.AlignmentFlag.AlignCenter, str(n) if n < 100 else "99")
            p.setFont(font)
        lr = QtCore.QRectF(rr.x(), pic.bottom(), rr.width(), self.label_h)
        took = 0
        if r["kind"] == "sequence":
            hs = SH.holds(self.owner.ctx._shell)
            h = hs.held.get(r["id"])
            if h is not None:
                took = draw_hold(p, t, lr.toRect(), hs.state(r["id"]), h.user)
        p.setPen(t.color("text_bright" if chosen else "text"))
        p.drawText(lr.adjusted(3 + (3 if took else 0), 0, -3 - took, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(label, QtCore.Qt.TextElideMode.ElideRight, int(lr.width() - 6 - took)))
        return pic

    def draw_coming(self, p, r, pic, label):
        """A clip whose picture isn't made yet (the engine makes them in the background, and
        a busy or new engine can take a while): a card with its name, its size and length,
        and that its picture is coming, never a black box.
        A clip with no picture says it is sound."""
        t = self.owner.ctx.theme
        p.fillRect(pic, t.color("base"))
        p.setPen(QtGui.QPen(t.color("edge"), 1))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(pic.adjusted(0.5, 0.5, -0.5, -0.5))
        i = r["info"]
        sound = not i.get("width")
        bits = [] if sound else [f"{i['width']}×{i['height']}"]
        if i.get("length"):
            bits.append(duration(i["length"], _clip_rate(r)))
        font = p.font()
        big = QtGui.QFont(font)
        big.setBold(True)
        small = QtGui.QFont(font)
        small.setPointSizeF(font.pointSizeF() * 0.8)
        inner = pic.adjusted(6, 4, -6, -4)
        lines = [(big, t.color("text"), label), (small, t.color("text_dim"), " · ".join(bits)),
                 (small, t.color("text_dim"), TX.tr("sound") if sound else TX.tr("picture coming…"))]
        lines = [x for x in lines if x[2]]
        heights = [QtGui.QFontMetricsF(f).height() for f, _, _ in lines]
        y = inner.y() + max(0.0, (inner.height() - sum(heights)) / 2)
        for (f, colour, text), h in zip(lines, heights):
            if y + h > inner.bottom() + 1:
                break
            p.setFont(f)
            p.setPen(colour)
            p.drawText(QtCore.QRectF(inner.x(), y, inner.width(), h), QtCore.Qt.AlignmentFlag.AlignCenter,
                       QtGui.QFontMetricsF(f).elidedText(text, QtCore.Qt.TextElideMode.ElideRight, inner.width()))
            y += h
        p.setFont(font)

    def draw_board(self, p, stack, rr):
        """A stack's billboard over the picture of the frame at `rr`."""
        pic = QtCore.QRectF(rr.x(), rr.y(), rr.width(), rr.height() - self.label_h)
        clip = BB.clip_of(stack)
        img = None
        if clip is not None:
            img = self.thumbs.get((clip, self.tier(rr.width())))
            if img is None:
                img = self.latest.get(clip)
        BB.draw(p, pic, stack.get("name") or "", p.font(), color=BB.of(stack).get("color"), image=img)

    def map_height(self, pic):
        """The height of a sequence's small timeline, along the bottom of its picture."""
        return max(8.0, round(pic.height() * 0.24))

    def draw_sequence_map(self, p, r, pic):
        """A sequence's tracks as a small timeline along the bottom of its picture: each
        picture track above the sound tracks, an item a block, cuts showing as gaps."""
        t = self.owner.ctx.theme
        lanes = r["info"].get("map") or []
        length = r["info"].get("length") or 0
        h = self.map_height(pic)
        strip = QtCore.QRectF(pic.x(), pic.bottom() - h, pic.width(), h)
        p.fillRect(strip, QtGui.QColor(0, 0, 0, 190))
        if not lanes or length <= 0:
            return
        lh = (h - 2) / len(lanes)
        for n, (kind, items) in enumerate(lanes):
            y = strip.y() + 1 + n * lh
            colour = t.color({"Video": "clip_video", "Caption": "clip_caption"}.get(kind, "clip_audio"))
            for start, dur in items:
                x0 = strip.x() + start / length * strip.width()
                x1 = strip.x() + (start + dur) / length * strip.width()
                p.fillRect(QtCore.QRectF(x0, y + (0.5 if lh > 2 else 0), max(1.0, x1 - x0 - (1 if x1 - x0 > 3 else 0)), max(1.0, lh - (1 if lh > 2 else 0))), colour)

    def paintEvent(self, e):
        t = self.owner.ctx.theme
        self.layout_open()
        # The map follows what's drawn here; but the map sees through to the frames, so
        # its own repaint paints them under it: that one doesn't ask it again (it did,
        # and the two drew each other 40 times a second, the whole window with them).
        if self.map.isVisible() and not self.map.geometry().translated(-self.viewport().pos()).contains(e.rect()):
            self.map.update()
        p = QtGui.QPainter(self.viewport())
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.viewport().rect(), t.color("base"))
        p.translate(-self.offset())
        chosen = set(self.owner.chosen())
        d = self.drag
        moving = set(d["ids"]) if d and d["what"] == "move" else set()
        places = d["places"] if d else None
        shown = self.shown()
        W = self.W()
        sizes = self.owner.view.get(SIZES) or {}
        places = places or self.owner.places
        for rid in self.own_frames():
            pl = places.get(str(rid))
            if pl is None:
                continue
            w = W * float(sizes.get(str(rid), 1.0))
            rr = QtCore.QRectF(pl[0] * W, pl[1] * W, w, w * 9 / 16 + self.label_h)
            if not rr.intersects(shown.adjusted(-8, -8, 8, 8)):
                continue
            r = self.owner.by_id[rid]
            s = self.top_of(rid)
            inside = len(chosen & set(s["ids"])) if s else 0
            if s:  # the frames under it, edges showing: rounded, in the stack color
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                for k in (2, 1):
                    back = rr.adjusted(0, 0, 0, -self.label_h).translated(3 * k, -3 * k)
                    p.setPen(QtGui.QPen(t.color("stack", 200 - 60 * k), 1))
                    p.setBrush(t.color("base").lighter(110 + 15 * (2 - k)))
                    p.drawRoundedRect(back, STACK_R, STACK_R)
            label = (s.get("name") or r["name"]) if s else r["name"]
            if s:
                p.save()
                path = QtGui.QPainterPath()
                path.addRoundedRect(rr, STACK_R, STACK_R)
                p.setClipPath(path)
            self.draw_frame(p, r, rr, label, rid in chosen or inside)
            board = BB.of(s) if s else None
            if board:  # its cover, over its top frame's picture
                self.draw_board(p, s, rr)
            elif r["kind"] == CLIP and r["info"].get("alpha"):
                self.alpha_badge(p, rr)
            if not board and r["kind"] == CLIP and isinstance(r["props"].get(SHOT_SCRIPT), dict):
                self.script_badge(p, rr, r["props"][SHOT_SCRIPT].get("app"), bool(r["info"].get("alpha")))
            if not board and r["kind"] == MULTICAM:
                self.text_badge(p, rr, multicam_text(r), False)
            if s:
                p.restore()
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                p.setPen(QtGui.QPen(t.color("stack"), 2))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rr.adjusted(-1, -1, 1, 1), STACK_R, STACK_R)
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
                b = self.badge(rr)
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("selected") if inside else QtGui.QColor(0, 0, 0, 170))
                p.drawRoundedRect(b, 7, 7)
                p.setPen(t.color("text_bright"))
                p.drawText(b, QtCore.Qt.AlignmentFlag.AlignCenter, f"{inside}/{len(s['ids'])}" if inside else str(len(s["ids"])))
            if rid in chosen or inside:
                p.setPen(QtGui.QPen(t.color("selected"), 2 if rid not in moving else 1))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                if s:
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                    p.drawRoundedRect(rr.adjusted(-1, -1, 1, 1), STACK_R, STACK_R)
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
                else:
                    p.drawRect(rr.adjusted(-1, -1, 1, 1))
                if rid in chosen:
                    p.fillRect(QtCore.QRectF(rr.right() - 6, rr.bottom() - 6, 6, 6), t.color("selected"))  # the corner that sizes it
            if d and d["what"] == "move" and d.get("onto") == rid:
                p.setPen(QtGui.QPen(t.color("highlight"), 3))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(rr.adjusted(-3, -3, 3, 3))
        if self.open is not None:
            p.setPen(QtGui.QPen(t.color("highlight"), 1))
            p.setBrush(t.color("base").darker(130))
            p.drawRect(self.spread)
            if self.board_rect is not None:
                self.draw_board(p, self.top_of(self.open), self.board_rect)
                p.setPen(t.color("text_dim"))
                p.drawText(self.label_rect(self.board_rect), QtCore.Qt.AlignmentFlag.AlignCenter, "billboard")
            for rid, rr in self.open_rects.items():
                self.draw_frame(p, self.owner.by_id[rid], rr, self.owner.by_id[rid]["name"], rid in chosen)
                if rid in chosen:
                    p.setPen(QtGui.QPen(t.color("selected"), 2))
                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                    p.drawRect(rr.adjusted(-1, -1, 1, 1))
            if d and d["what"] == "member" and d["moved"]:
                if d["out"]:
                    ghost = QtCore.QRectF(d["pos"] - d["grab"], self.open_rects[d["id"]].size())
                    p.setPen(QtGui.QPen(t.color("highlight"), 1, QtCore.Qt.PenStyle.DashLine))
                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                    p.drawRect(ghost)
                else:
                    slot = list(self.open_rects.values())[d["target"]]
                    p.fillRect(QtCore.QRectF(slot.x() - self.gap() / 2 - 2, slot.y(), 4, slot.height()), t.color("highlight"))
        if d and d["what"] == "copy" and d["moved"]:
            r0 = self.rect_of(d["ids"][0])
            ghost = r0.translated(d["pos"] - d["start"])
            p.setPen(QtGui.QPen(t.color("highlight"), 1, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(ghost)
            p.setPen(t.color("text_bright"))
            p.drawText(ghost, QtCore.Qt.AlignmentFlag.AlignCenter, "+ subclip")
        if self.held_open is not None:
            rid, kind = self.held_open
            r = self.owner.by_id[rid]
            p.setPen(QtGui.QPen(t.color("highlight"), 1))
            p.setBrush(t.color("base").darker(130))
            p.drawRect(self.spread)
            head = QtCore.QRectF(self.spread.x() + self.gap(), self.spread.y() + 2, self.spread.width() - 2 * self.gap(), HEADER_H)
            draw_icon(p, kind, QtCore.QRectF(head.x(), head.y() + 2, ICON, ICON), t.color("text"))
            p.setPen(t.color("text"))
            p.drawText(head.adjusted(ICON + 4, 0, 0, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(TX.tr("{kind} of {name}", kind=held_title(kind), name=r['name']), QtCore.Qt.TextElideMode.ElideRight, int(head.width() - ICON - 4)))
            for aid, rr in self.item_rects.items():
                a = self.item(aid)
                if a is not None:
                    self.draw_item(p, r, a, rr, aid in self.chosen_items)
        if self.band is not None:
            p.setPen(QtGui.QPen(t.color("highlight"), 1))
            c = t.color("highlight")
            c.setAlpha(60)
            p.setBrush(c)
            p.drawRect(self.band.normalized())

    def draw_item(self, p, r, a, rr, chosen):
        """One thing a clip holds, in a slot of its open contents."""
        t = self.owner.ctx.theme
        A = QtCore.Qt.AlignmentFlag
        body = QtCore.QRectF(rr.x(), rr.y(), rr.width(), rr.height() - self.label_h)
        p.fillRect(body, t.color("base").darker(170))
        kind, props = held_kind(a["kind"]), a.get("props") or {}
        p.setPen(t.color("text"))
        if kind == NOTE:
            p.drawText(body.adjusted(6, 4, -6, -4), A.AlignLeft | A.AlignTop | QtCore.Qt.TextFlag.TextWordWrap, str(props.get(TEXT, "")))
            label = TX.tr("whole clip") if props.get(WHOLE) else timecode(r["info"].get("start", 0) + a["start"], _clip_rate(r))
        elif kind == DOCUMENT:
            s = min(body.width(), body.height()) * 0.45
            draw_icon(p, DOCUMENT, QtCore.QRectF(body.center().x() - s / 2, body.center().y() - s / 2, s, s), t.color("text"))
            label = props.get(NAME) or doc_name(str(props.get(URL, "")))
        elif kind == IMAGE:
            img = self.image(props.get(FILE))
            if img is not None:
                sz = img.size().scaled(body.size().toSize(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
                p.drawImage(QtCore.QRectF(body.center().x() - sz.width() / 2, body.center().y() - sz.height() / 2, sz.width(), sz.height()), img)
            else:
                p.drawText(body, A.AlignCenter, TX.tr("no picture"))
            label = props.get(NAME) or "image"
        else:
            p.drawText(body.adjusted(6, 4, -6, -4), A.AlignLeft | A.AlignTop | QtCore.Qt.TextFlag.TextWordWrap, json.dumps(props)[:300])
            label = a["kind"]
        lr = QtCore.QRectF(rr.x(), body.bottom(), rr.width(), self.label_h)
        p.setPen(t.color("text_bright" if chosen else "text_dim"))
        p.drawText(lr.adjusted(3, 0, -3, 0), A.AlignLeft | A.AlignVCenter, p.fontMetrics().elidedText(label, QtCore.Qt.TextElideMode.ElideRight, int(lr.width() - 6)))
        if chosen:
            p.setPen(QtGui.QPen(t.color("selected"), 2))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(rr.adjusted(-1, -1, 1, 1))

    # The mouse.

    def choose(self, rid, mods):
        """Clicked: chosen alone, or added or let go with Ctrl, added with Shift."""
        M = QtCore.Qt.KeyboardModifier
        chosen = self.owner.chosen()
        if mods & M.ControlModifier:
            chosen = [i for i in chosen if i != rid] if rid in chosen else chosen + [rid]
        elif mods & M.ShiftModifier:
            chosen = chosen if rid in chosen else chosen + [rid]
        elif rid not in chosen:
            chosen = [rid]
        self.owner.select(chosen, reveal=False)
        return chosen

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        M = QtCore.Qt.KeyboardModifier
        mods = e.modifiers()
        start = e.position() + self.offset()
        self.layout_open()
        if self.held_open is not None:
            if self.spread.contains(start):
                aid = self.item_at(start)
                if aid is not None:
                    if mods & M.ControlModifier:
                        self.chosen_items = [i for i in self.chosen_items if i != aid] if aid in self.chosen_items else self.chosen_items + [aid]
                    elif mods & M.ShiftModifier:
                        self.chosen_items = self.chosen_items if aid in self.chosen_items else self.chosen_items + [aid]
                    else:
                        self.chosen_items = [aid]
                self.viewport().update()
                return
            self.close_held()
        hit = self.icon_at(start)
        if hit is not None:
            self.owner.select([hit[0]], reveal=False)
            self.open_held(*hit)
            return
        if self.open is not None:
            if self.spread.contains(start):
                rid = self.at(e.position())
                if rid is not None:
                    self.choose(rid, mods)
                    self.picked = rid
                    self.drag = {"what": "member", "id": rid, "start": start, "pos": start, "moved": False, "out": False, "target": 0,
                                 "plain": not mods & (M.ControlModifier | M.ShiftModifier), "grab": start - self.open_rects[rid].topLeft(), "places": None}
                self.viewport().update()
                return
            self.close_stack()
        self.picked = None
        rid = self.at(e.position())
        if rid is not None and self.top_of(rid) and self.badge(self.rect_of(rid)).contains(start):
            self.open_stack(rid)
            return
        if rid is not None and self.corner(rid, e.position()):
            self.drag = {"what": "size", "ids": [rid], "start": start, "places": None, "scale": self.size_of(rid)[0] / self.W()}
            return
        if rid is None:
            if not mods & (M.ControlModifier | M.ShiftModifier):
                self.owner.select([], reveal=False)
            self.band = QtCore.QRectF(start, start)
            self.drag = {"what": "band", "keep": set(self.owner.chosen()), "start": start, "places": None}
            self.viewport().update()
            return
        if mods & M.AltModifier:  # a copy of it, as a subclip, where it is dropped
            self.owner.select([rid], reveal=False)
            self.drag = {"what": "copy", "ids": [rid], "start": start, "places": None, "moved": False, "pos": start}
            return
        chosen = self.choose(rid, mods)
        self.drag = {"what": "move", "ids": [i for i in chosen if str(i) in self.owner.places and i in self.rects()], "start": start, "places": None,
                     "moved": False, "onto": None, "clicked": rid, "plain": not mods & (M.ControlModifier | M.ShiftModifier)}
        self.viewport().update()

    def mouseMoveEvent(self, e):
        d = self.drag
        pos = e.position() + self.offset()
        if d is None:
            rid = self.at(e.position())
            self.viewport().setCursor(QtCore.Qt.CursorShape.SizeFDiagCursor if rid is not None and self.open is None and self.corner(rid, e.position())
                                      else QtCore.Qt.CursorShape.ArrowCursor)
            return
        if d["what"] == "band":
            self.band = QtCore.QRectF(d["start"], pos)
            inside = [rid for rid, r in self.rects().items() if r.intersects(self.band.normalized())]
            self.owner.select(sorted(d["keep"] | set(inside)), reveal=False)
        elif d["what"] == "size":
            r = self.rect_of(d["ids"][0])
            w = max(40.0, pos.x() - r.x())
            scale = w / self.W()
            if abs(scale - 1) < 0.04:
                scale = 1.0  # back to the bin's size
            d["scale"] = scale
            sizes = dict(self.owner.view.get(SIZES) or {})
            sizes[str(d["ids"][0])] = scale
            self.owner.view[SIZES] = sizes  # shown now, kept on release
        elif d["what"] == "copy":
            delta = pos - d["start"]
            d["moved"] = d["moved"] or abs(delta.x()) + abs(delta.y()) >= 4
            d["pos"] = pos
        elif d["what"] == "move" and d["moved"] and not self.viewport().rect().contains(e.position().toPoint()):
            self.drag_out(d)  # out of the bin: to the timeline, or another bin
            return
        elif d["what"] == "member":
            delta = pos - d["start"]
            if not d["moved"] and abs(delta.x()) + abs(delta.y()) < 4:
                return
            d["moved"], d["pos"] = True, pos
            if not self.viewport().rect().contains(e.position().toPoint()):
                # Out of the bin altogether: to a monitor, the timeline or another bin, as
                # any frame goes. It stays in its stack (let go there, it was taken out and
                # put at a place far outside the bin's view, as good as gone).
                self.close_stack()
                self.drag_out({"ids": [d["id"]]}, only=True)
                return
            d["out"] = not self.spread.contains(pos)
            if not d["out"]:
                slots = list(self.open_rects.values())
                d["target"] = min(range(len(slots)), key=lambda k: (slots[k].center() - pos).manhattanLength())
        else:
            delta = pos - d["start"]
            if not d["moved"] and abs(delta.x()) + abs(delta.y()) < 4:
                return
            d["moved"] = True
            d["delta"] = delta
            d["places"] = self.moved(d["ids"], delta, snap=not self.n_held)
            d["onto"] = self.onto(d["ids"], pos)
        self.viewport().update()

    def drag_out(self, d, only=False):
        """The chosen clips dragged out of the bin, in storyboard order: dropped on the
        timeline they are edited in; on another bin, added to it. The frames stay put.
        `only`: the dragged ones alone (a frame out of an open stack), whatever is chosen."""
        self.drag = None
        self.viewport().update()
        ids = d["ids"] if only else self.owner.storyboard_order() or d["ids"]
        m = QtCore.QMimeData()
        m.setData(MIME, json.dumps(ids).encode())
        drag = QtGui.QDrag(self)
        drag.setMimeData(m)
        drag.exec(QtCore.Qt.DropAction.CopyAction)

    def onto(self, ids, pos):
        """The frame the pointer is over, with frames dragged onto it: they stack there."""
        for rid, r in self.rects().items():
            if rid not in ids and r.adjusted(0, 0, 0, -self.label_h).contains(pos):
                return rid
        return None

    def moved(self, ids, delta, snap):
        """The places with `ids` moved by `delta`, the group snapped to the other frames'
        edges (the gap apart, or in line) where an edge comes within SNAP_PX."""
        W, g = self.W(), self.gap()
        places = dict(self.owner.places)
        group = [self.rect_of(i) for i in ids]
        if not group:
            return places
        box = group[0]
        for r in group[1:]:
            box = box.united(r)
        box = box.translated(delta)
        dx, dy = delta.x(), delta.y()
        if snap:
            best_x, best_y = None, None
            for rid, o in self.rects().items():
                if rid in ids:
                    continue
                near_y = box.top() < o.bottom() + g + SNAP_PX and box.bottom() > o.top() - g - SNAP_PX
                near_x = box.left() < o.right() + g + SNAP_PX and box.right() > o.left() - g - SNAP_PX
                if near_y:
                    for want, have in ((o.right() + g, box.left()), (o.left() - g, box.right()), (o.left(), box.left()), (o.right(), box.right())):
                        if abs(want - have) <= SNAP_PX and (best_x is None or abs(want - have) < abs(best_x)):
                            best_x = want - have
                if near_x:
                    for want, have in ((o.bottom() + g, box.top()), (o.top() - g, box.bottom()), (o.top(), box.top()), (o.bottom(), box.bottom())):
                        if abs(want - have) <= SNAP_PX and (best_y is None or abs(want - have) < abs(best_y)):
                            best_y = want - have
            dx += best_x or 0
            dy += best_y or 0
        left, top = box.left() - delta.x() + dx, box.top() - delta.y() + dy
        dx -= min(0, left)  # nothing above or left of the bin's corner
        dy -= min(0, top)
        for i in ids:
            x, y = self.owner.places[str(i)]
            places[str(i)] = [(x * W + dx) / W, (y * W + dy) / W]
        return places

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if d is None:
            return
        if d["what"] == "band":
            self.band = None
        elif d["what"] == "size":
            sizes = dict(self.owner.view.get(SIZES) or {})
            if d["scale"] == 1.0:
                sizes.pop(str(d["ids"][0]), None)
            self.owner.set_view(SIZES, sizes)
            self.fetch()
        elif d["what"] == "member":
            if not d["moved"]:
                if d["plain"]:
                    self.owner.select([d["id"]], reveal=False)
                    self.closing.start(QtWidgets.QApplication.doubleClickInterval())  # one chosen: done with it
            elif d["out"]:
                # Where it is let go, kept inside what the bin shows: never a place out of sight.
                at = d["pos"] - d["grab"]
                seen = QtCore.QRectF(self.viewport().rect()).translated(self.offset())
                x = min(max(0.0, at.x()), max(0.0, seen.right() - self.W()))
                y = min(max(0.0, at.y()), max(0.0, seen.bottom() - self.W() * 0.6))
                self.close_stack()
                self.owner.take_out(d["id"], (x, y))
            else:
                self.owner.reorder(d["id"], d["target"])
        elif d["what"] == "copy":
            if d["moved"]:
                r = self.rect_of(d["ids"][0])
                at = d["pos"] - (d["start"] - r.topLeft())
                self.owner.subclip(d["ids"][0], place=(max(0.0, at.x()), max(0.0, at.y())))
        elif d["what"] == "move" and not d["moved"] and d["plain"]:
            self.owner.select([d["clicked"]], reveal=False)  # a plain click among several chosen: that one alone
        elif d["what"] == "move" and d["moved"] and d.get("onto") is not None:
            self.owner.stack(d["ids"], d["onto"])
        elif d["what"] == "move" and d["moved"] and d["places"]:
            self.owner.places = d["places"]
            self.owner.set_view(PLACES, d["places"])
        self.update_extent()
        self.viewport().update()

    def keyPressEvent(self, e):
        if e.key() == QtCore.Qt.Key.Key_N and not e.isAutoRepeat():
            self.n_held = True
            self.redrag()
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == QtCore.Qt.Key.Key_N and not e.isAutoRepeat():
            self.n_held = False
            self.redrag()
        else:
            super().keyReleaseEvent(e)

    def redrag(self):
        d = self.drag
        if d and d["what"] == "move" and d.get("delta") is not None:
            d["places"] = self.moved(d["ids"], d["delta"], snap=not self.n_held)
            self.viewport().update()

    def mouseDoubleClickEvent(self, e):
        if self.held_open is not None:
            a = self.item(self.item_at(e.position() + self.offset()))
            if a is not None:
                self.chosen_items = [a["id"]]
                self.owner.open_item(self.held_open[0], a)
            return
        if self.open is not None and self.board_rect is not None and self.board_rect.contains(e.position() + self.offset()):
            self.owner.billboard(stack=self.open)
            return
        rid = self.at(e.position())
        if rid is None:
            return
        if self.open is not None and rid in self.open_rects:  # a frame in the stack: into its monitor
            self.owner.select([rid], reveal=False)
            self.picked = rid
            self.close_stack()
            self.owner.load_row(self.owner.by_id[rid])
            return
        if self.open is None and self.top_of(rid):
            self.open_stack(rid)
            return
        self.owner.load_row(self.owner.by_id[rid])

    def wheelEvent(self, e):
        if e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            step = 1.12 if e.angleDelta().y() > 0 else 1 / 1.12
            self.owner.set_frame_width(round(self.W() * step))
            return
        super().wheelEvent(e)

    # Naming, in place.

    def ask_text(self, where, text, then, hint=""):
        """A line typed in place over `where` (content rect); `then(text)` once Enter or
        leaving it ends it."""
        ed = QtWidgets.QLineEdit(self.viewport())
        ed.setText(text)
        ed.setPlaceholderText(hint)
        ed.selectAll()
        ed.setGeometry(where.translated(-self.offset()).toRect())

        def done():
            if self.editor is not ed:
                return
            self.editor = None
            typed = ed.text().strip()
            QtCore.QTimer.singleShot(0, self.setFocus)  # after the key that ended it, so it is not the bin's too
            QtCore.QTimer.singleShot(0, lambda: (ed.hide(), ed.deleteLater()))
            then(typed)

        ed.editingFinished.connect(done)
        self.editor = ed
        ed.show()
        ed.setFocus()
        return ed

    def label_rect(self, rr):
        return QtCore.QRectF(rr.x(), rr.bottom() - self.label_h - 2, rr.width(), self.label_h + 4)

    def name(self, rid):
        """Type a new name under frame `rid`: a closed stack's own name (empty, its top
        frame's), else the clip's or sequence's."""
        self.layout_open()
        rr = self.open_rects.get(rid) or self.rect_of(rid)
        if rr is None:
            return None
        stack = self.top_of(rid) if rid not in self.open_rects else None
        r = self.owner.by_id[rid]

        def then(text):
            if stack is not None:
                self.owner.name_stack(rid, "" if text == r["name"] else text)
            elif text and text != r["name"]:
                self.owner.model.rename(r, text)

        return self.ask_text(self.label_rect(rr), (stack.get("name") or r["name"]) if stack else r["name"], then)

    # Drops, as on the list.

    def dragEnterEvent(self, e):
        if takes(e.mimeData()):
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        m = e.mimeData()
        if m.hasFormat(MEDIA_MIME):
            e.acceptProposedAction()
            self.owner.take(m)
        elif m.hasUrls():
            e.acceptProposedAction()
            rid = self.at(e.position())
            media = [u.toLocalFile() for u in m.urls() if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in MEDIA_TYPES - STILL_TYPES]
            if rid is not None and self.owner.by_id[rid]["kind"] == CLIP:  # on a clip: held by it, all but sound and moving picture
                self.owner.attach(rid, [u for u in m.urls() if not (u.isLocalFile() and u.toLocalFile() in media)])
                if media:
                    QtCore.QTimer.singleShot(0, lambda: self.owner.ingest(media))  # after the drop, never inside it
            else:
                from editbrain_shell import drops
                paths, why = drops.paths(m)
                if not paths:
                    self.owner.ctx.say(TX.tr("Nothing ingested: {why}", why=why))
                else:
                    drops.later(self.owner.ingest, paths)  # after the drop, never inside it
        elif m.hasFormat(MIME):
            e.acceptProposedAction()
            self.owner.add([int(i) for i in json.loads(bytes(m.data(MIME)).decode())])


# A bin, as a list.

class Column:
    def __init__(self, key, title, show, sort=None, edit=None, align=QtCore.Qt.AlignmentFlag.AlignLeft):
        self.key, self.title, self.show, self.sort, self.edit, self.align = key, title, show, sort or show, edit, align

    def shown(self):
        """Its title as shown: a built-in column's in the language chosen, a field's as it was named."""
        return TX.tr(self.title) if BY_KEY.get(self.key) is self else self.title


def _clip_rate(r):
    return tuple(r["info"].get("rate") or (24000, 1001))


def _alpha_text(r):
    """How a clip's alpha element is read; blank for a solid one."""
    i = r["info"]
    if r["kind"] != CLIP or not i.get("alpha"):
        return ""
    read = TX.tr(alpha.READS[i["alpha_read"]]) if i.get("alpha_read") in alpha.READS else ""
    return TX.tr("{read}, inverted", read=read) if i.get("alpha_invert") else read


def _recorded_text(r):
    """What a clip was recorded as, whether that was set by hand, and whether its highlights clip."""
    label = r["info"].get("colour_label") or ""
    if r["info"].get("colour", "auto") != "auto":
        label = TX.tr("{recorded} (set)", recorded=label)
    return TX.tr("{recorded} · highlights clipped", recorded=label) if r["info"].get("colour_note") else label


def _marks(r, which):
    v = r["props"].get(f"editbrain.mark_{which}")
    return "" if v is None else timecode(r["info"].get("start", 0) + v, _clip_rate(r))


def multicam_text(r):
    """What a multicam clip is, and how many angles it has."""
    n = len(r["props"].get("editbrain.angles") or [])
    return f"MC · {n} angle{'s' if n != 1 else ''}"


RIGHT = QtCore.Qt.AlignmentFlag.AlignRight
BUILT_IN = [
    Column("name", TX.tr_later("Name"), lambda r: r["name"], lambda r: r["name"].lower(), edit=NAME),
    Column("duration", TX.tr_later("Duration"), lambda r: duration(r["info"].get("length", 0), _clip_rate(r)), lambda r: r["info"].get("length", 0), align=RIGHT),
    Column("tracks", TX.tr_later("Tracks"), lambda r: (multicam_text(r) + " · " if r["kind"] == MULTICAM else "") + " ".join(r["info"].get("tracks", [])), lambda r: len(r["info"].get("tracks", []))),
    Column("held", TX.tr_later("Held by"), lambda r: r.get("held_by", ""), lambda r: r.get("held_by", "")),
    Column("channels", TX.tr_later("Channels"), lambda r: r["info"].get("channels") or ""),
    Column("color", TX.tr_later("Color"), lambda r: "", lambda r: r["props"].get(COLOR) or ""),
    Column("start", TX.tr_later("Start"), lambda r: timecode(r["info"].get("start", 0), _clip_rate(r)) if r["kind"] in CLIPS else "", lambda r: r["info"].get("start", 0), align=RIGHT),
    Column("end", TX.tr_later("End"), lambda r: timecode(r["info"].get("start", 0) + r["info"].get("length", 0), _clip_rate(r)) if r["kind"] in CLIPS else "",
           lambda r: r["info"].get("start", 0) + r["info"].get("length", 0), align=RIGHT),
    Column("mark_in", TX.tr_later("Mark in"), lambda r: _marks(r, "in"), align=RIGHT),
    Column("mark_out", TX.tr_later("Mark out"), lambda r: _marks(r, "out"), align=RIGHT),
    Column("size", TX.tr_later("Size"), lambda r: f"{r['info']['width']}x{r['info']['height']}" if r["info"].get("width") else "", lambda r: r["info"].get("width", 0) * r["info"].get("height", 0)),
    Column("rate", TX.tr_later("Rate"), lambda r: f"{r['info']['rate'][0] / r['info']['rate'][1]:.3f}".rstrip("0").rstrip(".") if r["info"].get("rate") else "",
           lambda r: r["info"]["rate"][0] / r["info"]["rate"][1] if r["info"].get("rate") else 0, align=RIGHT),
    Column("reel", TX.tr_later("Reel"), lambda r: r["info"].get("reel") or ""),
    Column("alpha", TX.tr_later("Alpha"), lambda r: _alpha_text(r)),
    Column("script", TX.tr_later("Script"), lambda r: {"nuke": "Nuke", "fusion": "Fusion"}.get((r["props"].get(SHOT_SCRIPT) or {}).get("app"), "") if r["kind"] == CLIP else ""),
    Column("recorded", TX.tr_later("Recorded as"), lambda r: _recorded_text(r)),
    Column("created", TX.tr_later("Made"), lambda r: r["info"].get("created") or ""),
    Column("online", TX.tr_later("Media"), lambda r: "" if r["kind"] not in CLIPS else "offline" if not r["info"].get("online", True) or r["info"].get("error") else "online"),
]
for _k, _t in HELD:
    BUILT_IN.append(Column(_t.lower(), _t, lambda r, k=_k: str(len(r.get("held", {}).get(k) or [])) or "" if r.get("held", {}).get(k) else "",
                           lambda r, k=_k: len(r.get("held", {}).get(k) or []), align=RIGHT))
BUILT_IN.append(Column("note", TX.tr_later("Note"), lambda r: str(((r.get("held", {}).get(NOTE) or [{}])[0].get("props") or {}).get(TEXT, ""))))
BUILT_IN.append(Column("subclip_of", TX.tr_later("Subclip of"), lambda r: r.get("of_name", "")))
# Who is in a take and its kinds of shot, from the faces found (characters.py): looked up
# only while one of these columns shows.
CHARACTER_COLUMNS = ("characters", "shots")
BUILT_IN.append(Column("characters", TX.tr_later("Characters"), lambda r: r.get("characters", "")))
BUILT_IN.append(Column("shots", TX.tr_later("Shots"), lambda r: r.get("shots", "")))
HELD_COLUMNS = {_t.lower(): _k for _k, _t in HELD}  # a count's column -> its kind
BY_KEY = {c.key: c for c in BUILT_IN}


def field_column(f):
    key = FIELD + f["key"]
    return Column("field:" + f["key"], f.get("name") or f["key"], lambda r: str(r["props"].get(key, "") or ""), lambda r: str(r["props"].get(key, "") or "").lower(), edit=key)


class Model(QtCore.QAbstractTableModel):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.rows, self.columns = [], []

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if orientation == QtCore.Qt.Orientation.Horizontal and role == QtCore.Qt.ItemDataRole.DisplayRole and section < len(self.columns):
            return self.columns[section].shown()
        return None

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        r, c = self.rows[index.row()], self.columns[index.column()]
        R = QtCore.Qt.ItemDataRole
        if role == R.DisplayRole and c.key == "name" and r["id"] in self.owner.stack_of:
            s = self.owner.stack_of[r["id"]]
            if s["ids"][0] != r["id"]:
                return "      " + r["name"]
            arrow = "▾" if r["id"] in self.owner.unfolded else "▸"
            if BB.of(s) and s.get("name") and r["id"] not in self.owner.unfolded:
                return f"{arrow} {s['name']}  ({len(s['ids'])})"  # folded: its billboard's text is its row
            return f"{arrow} {s['name'] + ': ' if s.get('name') else ''}{r['name']}  ({len(s['ids'])})"
        if c.key == "held" and role in (R.DisplayRole, R.ForegroundRole) and r["kind"] == "sequence":
            hs = SH.holds(self.owner.ctx._shell)
            h = hs.held.get(r["id"])
            if h is None:
                return None
            if role == R.ForegroundRole:
                return self.owner.ctx.theme.color(hs.state(r["id"]))
            return TX.tr("You") if h.ours else f"{h.user} · {h.machine}"
        if role in (R.DisplayRole, R.EditRole):
            return c.show(r)
        if role == R.TextAlignmentRole:
            return int(c.align | QtCore.Qt.AlignmentFlag.AlignVCenter)
        if role == R.DecorationRole and c.key == "color":
            return colour_of(r, self.owner.default_colour, self.owner.ctx.theme.color("info"))
        if role == R.DecorationRole and c.key == "name":
            s = self.owner.stack_of.get(r["id"])
            if s and s["ids"][0] == r["id"] and (BB.of(s) or {}).get("color"):  # its billboard's color, as a chip
                pix = QtGui.QPixmap(12, 12)
                pix.fill(QtGui.QColor(BB.of(s)["color"]))
                return QtGui.QIcon(pix)
            S = QtWidgets.QStyle.StandardPixmap
            return self.owner.table.style().standardIcon(S.SP_FileDialogDetailedView if r["kind"] == "sequence" else S.SP_MediaPlay)
        if role == R.ForegroundRole and r["kind"] in CLIPS and (r["info"].get("error") or not r["info"].get("online", True)):
            return self.owner.ctx.theme.color("error")
        if r["kind"] == "sequence" and role in (R.ForegroundRole, R.ToolTipRole):
            hs = SH.holds(self.owner.ctx._shell)
            st = hs.state(r["id"])
            if st is not None:
                if role == R.ForegroundRole:
                    return self.owner.ctx.theme.color(st)
                return "\n".join(t for t in (hs.tip(r["id"], r["name"]), TX.tr(KEPT_TIP) if r["props"].get(KEPT) else "") if t)
        if role == R.ToolTipRole and r["info"].get("error"):
            return r["info"]["error"]
        if role == R.ToolTipRole and r["kind"] == "sequence" and r["props"].get(KEPT):
            return TX.tr(KEPT_TIP)
        return None

    def flags(self, index):
        f = super().flags(index) | QtCore.Qt.ItemFlag.ItemIsDragEnabled
        if self.columns[index.column()].edit:
            f |= QtCore.Qt.ItemFlag.ItemIsEditable
        return f

    def setData(self, index, value, role=QtCore.Qt.ItemDataRole.EditRole):
        r, c = self.rows[index.row()], self.columns[index.column()]
        value = str(value).strip()
        if not c.edit or value == c.show(r):
            return False
        if c.edit == NAME and not value:
            return False
        self.set(r, c.edit, value)
        return True

    def rename(self, r, name):
        self.set(r, NAME, name)

    def set(self, r, key, value):
        e = self.owner.ctx.engine
        if r["kind"] == "sequence" and key == NAME:
            e.set_property(r["id"], NAME, value)  # a sequence's name is kept as its property too
        elif value:
            e.set_property(r["id"], key, value)
        else:
            e.set_property(r["id"], key, remove=True)

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, indexes):
        m = QtCore.QMimeData()
        ids = list(dict.fromkeys(self.rows[i.row()]["id"] for i in indexes))
        m.setData(MIME, json.dumps(ids).encode())
        return m

    def reset(self, rows, columns):
        self.beginResetModel()
        self.rows, self.columns = rows, columns
        self.endResetModel()

    def update(self, rows, columns):
        """The same rows in the same order and the same columns, as they now are: shown
        where they are (what is chosen, scrolled to and hidden all stay). False if they
        are not the same rows: reset then."""
        if [r["id"] for r in rows] != [r["id"] for r in self.rows] or [c.key for c in columns] != [c.key for c in self.columns]:
            return False
        changed = [n for n, (a, b) in enumerate(zip(self.rows, rows)) if a != b]
        self.rows, self.columns = rows, columns
        for n in changed:
            self.dataChanged.emit(self.index(n, 0), self.index(n, len(columns) - 1))
        return True


class Table(QtWidgets.QTableView):
    """The rows; files dropped from the desktop are ingested into the bin, clips dropped
    from another bin are added to it."""

    def changeEvent(self, e):
        if e.type() == QtCore.QEvent.Type.FontChange:  # the bins' text size: rows fit it
            self.verticalHeader().setDefaultSectionSize(max(22, self.fontMetrics().height() + 8))
        super().changeEvent(e)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(QtCore.Qt.DropAction.CopyAction)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed | QtWidgets.QAbstractItemView.EditTrigger.SelectedClicked)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(22)
        self.horizontalHeader().setSectionsMovable(True)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)

    def contextMenuEvent(self, e):
        ix = self.indexAt(e.pos())
        if ix.isValid():
            self.owner.clip_menu(e.globalPos(), self.owner.model.rows[ix.row()]["id"])
        else:
            self.owner.empty_menu(e.globalPos())

    def mousePressEvent(self, e):
        ix = self.indexAt(e.position().toPoint())
        if ix.isValid() and self.owner.model.columns[ix.column()].key == "name":
            rid = self.owner.model.rows[ix.row()]["id"]
            s = self.owner.stack_of.get(rid)
            if s and s["ids"][0] == rid and e.position().x() - self.visualRect(ix).x() < 40:
                self.owner.fold(rid)
                return
        if ix.isValid() and self.owner.model.columns[ix.column()].key in HELD_COLUMNS and e.button() == QtCore.Qt.MouseButton.LeftButton:
            r = self.owner.model.rows[ix.row()]
            items = r.get("held", {}).get(HELD_COLUMNS[self.owner.model.columns[ix.column()].key]) or []
            if items:
                self.owner.select([r["id"]], reveal=False)
                m = M.Menu(self.owner.ctx, None, r.get("name") or TX.tr("Clip"), help="panel/bin", parent=self)  # what the clip holds: no place of its own
                for a in items:
                    m.do(self.owner.item_title(r, a), lambda a=a: self.owner.open_item(r["id"], a))
                m.exec(self.viewport().mapToGlobal(e.position().toPoint()))
                return
        super().mousePressEvent(e)

    def dragEnterEvent(self, e):
        if takes(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if takes(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        md = e.mimeData()
        if takes(md):
            e.acceptProposedAction()
            ix = self.indexAt(e.position().toPoint())
            if not (md.hasFormat(MIME) and ix.isValid() and self.dropped_on(json.loads(bytes(md.data(MIME)).decode()), self.owner.model.rows[ix.row()]["id"])):
                self.owner.take(md)
        else:
            super().dropEvent(e)

    def dropped_on(self, ids, row):
        """This bin's own rows `ids` let go on the row `row`: onto a stack's row, they join
        that stack, as frames dragged onto it do. True if that was done."""
        o = self.owner
        st = o.stack_of.get(row)
        mine = {r["id"] for r in o.model.rows}
        ids = [i for i in ids if i not in (st["ids"] if st else ())]
        if st is None or not ids or not set(ids) <= mine:
            return False
        o.stack(ids, st["ids"][0])
        return True



@registry.panel("bin", "Bin")
class Bin(registry.Panel):
    """One bin's clips and sequences, as a list or as frames (args: bin, its id)."""

    keys = {"enter": "bin.load", "ctrl+v": "bin.paste_files", "numenter": "bin.load", "delete": "bin.delete", "ctrl+a": "bin.select_all",
            "ctrl+shift+t": "bin.thumbnail_to_in", "ctrl+g": "bin.stack", "ctrl+shift+g": "bin.unstack", "ctrl+b": "bin.billboard", "ctrl+arrowup": "bin.stack_top",
            "escape": "bin.close_stack", "f2": "bin.rename", "alt+arrowright": "bin.next_take", "alt+arrowleft": "bin.previous_take",
            "ctrl+alt+n": "bin.add_note", "alt+v": "bin.storyboard_splice", "alt+b": "bin.storyboard_overwrite", "alt+s": "bin.subclip", "ctrl+shift+n": "editbrain.new_sequence", "ctrl+d": "bin.duplicate", "alt+m": "bin.toggle_map",
            **{f"{m}arrow{d}": f"bin.choose_{d}{'_more' if m else ''}" for d in ("left", "right", "up", "down") for m in ("", "shift+")}}

    def build(self):
        self.bin = int(self.ctx.args.get("bin", 0))
        self.view = {}
        self.fields = []
        self.name_next = None
        self.rename_timer = QtCore.QTimer(singleShot=True, interval=150)
        self.rename_timer.timeout.connect(self.name_made)
        self.model = Model(self)
        self.table = Table(self)
        self.table.setModel(self.model)
        self.table.doubleClicked.connect(lambda ix: self.load_row(self.model.rows[ix.row()]))
        h = self.table.horizontalHeader()
        h.customContextMenuRequested.connect(self.header_menu)
        h.sectionClicked.connect(self.sort_by)
        h.sectionResized.connect(lambda *_: self.keep_timer.start())
        h.sectionMoved.connect(lambda *_: self.keep_timer.start())
        self.keep_timer = QtCore.QTimer(singleShot=True, interval=300)
        self.keep_timer.timeout.connect(self.keep_columns)
        self.width_timer = QtCore.QTimer(singleShot=True, interval=300)
        self.width_timer.timeout.connect(self.keep_frame_width)
        self.reload_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.reload_timer.timeout.connect(self.reload)
        self.places = {}
        self.said_gone = None  # False once the bin is found in the project, True if it isn't
        self.scrolled_back = False
        self.gap = 8
        self.rows_all = []
        self.stacks, self.stack_of, self.by_id = [], {}, {}
        self.default_colour = DEFAULT_CLIP_COLOUR  # what a clip shows until given a color
        self.unfolded = set()  # the stacks opened out in the list
        self.wants = "all"  # how much the next reload reads: "all", or only its "sequences" (on_event)
        self.kept = None  # what the last whole reload read of its clips, for a reload of its sequences alone
        self.seq_sigs = {}  # sequence id -> a signature of its items: when it changes, its picture is asked for again
        self.clip_sigs = {}  # clip id -> a signature of what the catalog says of it, likewise
        self.frames = FrameView(self)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.frames.viewport().update())
        self.views = QtWidgets.QStackedWidget()
        self.views.addWidget(self.table)
        self.views.addWidget(self.frames)
        bar = QtWidgets.QToolBar()
        bar.setIconSize(QtCore.QSize(14, 14))
        group = QtGui.QActionGroup(bar)
        self.as_list = bar.addAction(TX.tr("List"), lambda: self.show_as("list"))
        self.as_frames = bar.addAction(TX.tr("Frames"), lambda: self.show_as("frames"))
        for a, name in ((self.as_list, "bin.show_list"), (self.as_frames, "bin.show_frames")):
            a.setCheckable(True)
            group.addAction(a)
            H.tag(bar.widgetForAction(a), name)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(80, 480)
        self.slider.setFixedWidth(140)
        self.slider.setToolTip(TX.tr("Frame size"))
        self.slider.valueChanged.connect(self.set_frame_width)
        self.slider_action = bar.addWidget(self.slider)
        self.map_action = bar.addAction(TX.tr("Map"), self.toggle_map)
        self.map_action.setCheckable(True)
        self.map_action.setToolTip(TX.tr("The bin map: every frame in small, the part in view marked (all bins)"))
        H.tag(bar.widgetForAction(self.map_action), "bin.toggle_map")
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.banner = SH.Notice()
        lay.addWidget(self.banner)
        bar.hide()  # its actions are the header's model (docs/design-guide.md): List / Frames, the size, Map
        self.toolbar = bar
        self.hdr = self.make_header()
        lay.addWidget(self.views, 1)
        self.incoming = IN.Incoming(self)  # files coming in (docs/projects-and-media.md)
        lay.addWidget(self.incoming)
        self.freed_by = None  # who closed it while it was open here read-only
        if self.bin:
            SH.hold(self.ctx, self.bin)  # opening a bin holds it, if nobody else does
        SH.holds(self.ctx._shell).changed.connect(self.holds_changed)
        self.reload()
        self.show_lock()
        return w

    # Who holds it.

    def holds_changed(self):
        try:
            self.show_lock()
            self.table.viewport().update()
            self.frames.viewport().update()
        except RuntimeError:  # closed
            pass

    def locked_why(self):
        """Why this bin can't be changed here (someone else holds it), or None."""
        h = SH.holds(self.ctx._shell).holder(self.bin)
        return f"{h.user} has {h.name}" if h is not None else None

    def show_lock(self):
        """The banner over the clips: who has it and what can be done, or that it came
        free; nothing while it's yours or nobody's."""
        hs = SH.holds(self.ctx._shell)
        st, h = hs.state(self.bin), hs.holder(self.bin)
        th = self.ctx._shell.theme
        if st == "locked":
            self.freed_by = None
            buttons = [(TX.tr("Ask {user} for it", user=h.user), lambda: self.ctx.run("sharing.ask", oid=self.bin))]
            text = TX.tr("{name} is {held}. You can play, mark and cut from its clips.", name=h.name, held=SH.held_text(h))
            if h.stale:
                text = TX.tr("{name} is {held}; their engine seems to have stopped.", name=h.name, held=SH.held_text(h))
                buttons = [(TX.tr("Take over…"), lambda: self.ctx.run("sharing.take_over", oid=self.bin))]
            self.banner.say("locked", text, buttons, closable=False, theme=th)
        elif st is None and self.freed_by is not None:
            name = self.freed_by.name
            self.banner.say("yours", TX.tr("{user} closed {name}: it's free to edit", user=self.freed_by.user, name=name),
                            [(TX.tr("Open for editing"), lambda: self.ctx.run("sharing.open_for_editing", oid=self.bin))], theme=th)
        else:
            self.freed_by = None
            self.banner.dismiss()

    def came_free(self, h):
        """Whoever held it let go while it was open here."""
        self.freed_by = h
        self.show_lock()

    # List or frames.

    def show_as(self, mode):
        if (self.view.get(MODE) or "list") != mode:
            self.set_view(MODE, mode)
        self.show_mode()

    def make_header(self):
        """The header (docs/design-guide.md): List / Frames, the frame size and Map (in
        frames), Sort and Arrange (their menus), Ingest, New sequence."""
        ctx = self.ctx
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(int(ctx.theme.size("space_1")))
        self.mode_seg = CT.Segmented(ctx, [("list", TX.tr("List")), ("frames", TX.tr("Frames"))], self.view.get(MODE) or "list", on_change=self.show_as)
        H.tag(self.mode_seg.buttons["list"], "bin.show_list")
        H.tag(self.mode_seg.buttons["frames"], "bin.show_frames")
        h.addWidget(self.mode_seg)
        self.slider = CT.Slider(ctx, 80, 480, 160, default=160, decimals=0, step=8, on_change=lambda v, _final: self.set_frame_width(v))
        self.slider.setFixedWidth(110)
        self.slider.setToolTip(TX.tr("Frame size"))
        h.addWidget(self.slider)
        self.map_button = CT.IconButton(ctx, "bin.toggle_map", checkable=True, on_click=lambda _on: self.toggle_map())
        h.addWidget(self.map_button)
        h.addSpacing(int(ctx.theme.size("space_2")))
        self.sort_button = CT.Button(ctx, TX.tr("Sort"), kind="ghost", on_click=lambda: self.bar_menu("sort"), menu=True)
        self.arrange_button = CT.Button(ctx, TX.tr("Arrange"), kind="ghost", on_click=lambda: self.bar_menu("arrange"), menu=True)
        for b in (self.sort_button, self.arrange_button):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            h.addWidget(b)
        h.addSpacing(int(ctx.theme.size("space_2")))
        for name in ("bin.ingest", "editbrain.new_sequence"):
            h.addWidget(CT.IconButton(ctx, name, on_click=lambda n=name: self.ctx.run(n)))
        return w

    def header(self):
        return self.hdr

    def more_menu(self, at):
        """⋯: the bin's menu, as a right-click on no clip."""
        self.empty_menu(at)
        return True

    def bar_menu(self, which):
        """Sort or Arrange from the header: the same menus as a right-click's."""
        chosen = self.chosen() if hasattr(self, "chosen") else []
        b = self.sort_button if which == "sort" else self.arrange_button
        m = M.Menu(self.ctx, "bin.row" if chosen else "bin.empty", TX.tr("Sort") if which == "sort" else TX.tr("Arrange"), help="panel/bin", parent=self.views)
        (self.sort_menu if which == "sort" else self.arrange_menu)(m, chosen)
        m.exec(b.mapToGlobal(QtCore.QPoint(0, b.height())))

    def show_mode(self):
        frames = (self.view.get(MODE) or "list") == "frames"
        self.as_frames.setChecked(frames)
        self.as_list.setChecked(not frames)
        self.mode_seg.set_value("frames" if frames else "list")
        self.slider.setVisible(frames)
        self.map_button.setVisible(frames)
        on = map_pref(self.ctx.engine)["on"]
        self.map_action.setChecked(on)
        self.map_button.setChecked(on)
        self.map_button.refresh()
        shown = self.frames.isVisible()
        self.views.setCurrentWidget(self.frames if frames else self.table)
        if frames:
            self.slider.set_value(self.frames.W())
            if shown:  # else showing it refreshed it (showEvent): asking the engine twice took 20 of the 30 ms allowed
                self.frames.refresh()
            self.frames.show_map()

    def set_frame_width(self, w):
        """Every frame's size (frames given their own size keep it in proportion)."""
        w = max(80, min(480, int(w)))
        if w == self.frames.W():
            return
        self.view[FRAME_WIDTH] = w  # shown at once; kept once it stops changing
        self.width_timer.start()
        self.slider.set_value(w)
        self.frames.update_extent()
        self.frames.fetch()
        self.frames.viewport().update()

    def keep_frame_width(self):
        self.set_view(FRAME_WIDTH, self.frames.W())

    @registry.panel_action("bin.show_list", "Show the bin as a list")
    def show_list(self):
        """Show the bin as a list: a row for each clip and sequence, with columns to sort
        by, show, move and add."""
        self.show_as("list")

    @registry.panel_action("bin.toggle_map", "Show or hide the bin map")
    def toggle_map(self):
        """Every bin's map, in a corner of its frame view, on or off: the whole of the
        bin's frames in small, the part in view marked. A setting for all bins."""
        e = self.ctx.engine
        v = dict(e.preferences(MAP).get(MAP) or {})
        v["on"] = not map_pref(e)["on"]
        e.set_preference(MAP, v)

    @registry.panel_action("bin.show_frames", "Show the bin as frames")
    def show_frames(self):
        """Show the bin as frames: a picture of each clip, placed freely, to arrange, stack
        and storyboard."""
        self.show_as("frames")

    def colour_menu(self, m, clips):
        """None, the rainbow, another, or back to the color clips start with, for `clips`."""
        own = {(self.by_id.get(c, {}).get("props") or {}).get(COLOR) for c in clips}
        now = own.pop() if len(own) == 1 else ""
        m.do(TX.tr("None"), lambda: self.clip_colour(NO_COLOUR, clips), checked=now == NO_COLOUR)
        for name, hexa in CO.SWATCHES:
            pix = QtGui.QPixmap(12, 12)
            pix.fill(QtGui.QColor(hexa))
            m.do(TX.tr(name), lambda h=hexa: self.clip_colour(h, clips), icon=QtGui.QIcon(pix), checked=now == hexa)
        m.do(TX.tr("Other…"), lambda: self.pick_clip_colour(clips))
        m.sep()
        m.do(TX.tr("The color clips start with"), lambda: self.clip_colour("", clips), checked=now is None)

    def pick_clip_colour(self, clips):
        first = colour_of(self.by_id.get(clips[0], {"props": {}, "kind": CLIP}), self.default_colour)
        c = QtWidgets.QColorDialog.getColor(first or QtGui.QColor(self.default_colour), self.table, TX.tr("Clip color"))
        if c.isValid():
            self.clip_colour(c.name(), clips)

    @registry.panel_action("bin.clip_colour", "Color the chosen clips")
    def clip_colour(self, colour=None, clips=None):
        """Give the chosen clips (`clips`, else those chosen in the bin) a color: "#rrggbb",
        "none" for none, or "" for the color clips start with (Settings, Editing); with
        none said, the color is chosen in a box. Shown round each frame, on the bin map
        and in the Color column. One undo step."""
        clips = [int(c) for c in clips] if clips else [i for i in self.chosen() if self.by_id.get(i, {}).get("kind") in CLIPS]
        if not clips:
            raise RuntimeError(TX.tr("choose clips to color"))
        if colour is None:  # run from a menu or the palette: asked for
            return self.pick_clip_colour(clips)
        if colour and colour != NO_COLOUR and not QtGui.QColor.isValidColorName(colour):
            raise RuntimeError(TX.tr("{color} is not a color: \"#rrggbb\", \"none\" or \"\"", color=repr(colour)))
        self.ctx.engine.set_properties([(c, COLOR, colour or None) for c in clips], label=TX.trn("Color {n} clip", "Color {n} clips", len(clips)))
        return clips

    @registry.panel_action("bin.thumbnail_to_in", "Set the chosen clips' bin frames to their mark in")
    def thumbnail_to_in(self):
        """Each chosen clip's bin frame becomes the frame at its mark in (marked in the
        source monitor). Kept in the project, never an undo step."""
        e = self.ctx.engine
        clips = [r for r in self.model.rows if r["id"] in set(self.chosen()) and r["kind"] in CLIPS]
        if not clips:
            self.ctx.tip(TX.tr("Choose clips in the bin first"), self.views)
            return 0
        done = 0
        for r in clips:
            mark_in, _ = e.marks(r["id"])
            if mark_in is not None:
                e.set_thumbnail(r["id"], mark_in)
                done += 1
        if not done:
            self.ctx.tip(TX.tr("Mark in on the clip first (in the source monitor)"), self.views)
        else:
            self.ctx.say(TX.trn("Bin frame set to the mark in for {n} clip", "Bin frame set to the mark in for {n} clips", done)
                         + ("; " + TX.tr("{count} had no mark in", count=len(clips) - done) if done < len(clips) else ""))
        return done

    # Reading it.

    def on_event(self, event):
        if event.HasField("status"):
            self.incoming.follow(event.status)
            return
        if event.HasField("media"):
            # Media ingested again: the frames kept are of the file as it was.
            for clip in {k[0] for k in self.frames.thumbs}:
                self.frames.forget(clip, keep_shown=True)
            self.frames.viewport().update()
        if event.HasField("project"):
            # What changed decides how much is read again (an edit in a sequence read
            # every clip of every open bin again and made each list afresh: a second or
            # two of the shell not answering after each marker or cut in a feature project).
            # An edit inside a sequence leaves a bin's clips as they were:
            # a bin with no sequence isn't read at all, one with a sequence reads only
            # its sequences and keeps its list where it is.
            how = self.touched(event.project)
            if how == "nothing":
                return
            self.wants = "all" if "all" in (how, self.wants) else "sequences"
            self.reload_timer.start()
        elif event.HasField("view") and event.view.target in (self.bin, *(r["id"] for r in self.model.rows)):
            self.wants = "all"
            if event.view.key == THUMBNAIL:
                self.frames.forget(event.view.target)
            self.reload_timer.start()
        elif event.HasField("preference") and event.preference.key in (SNAP_GAP, CLIP_COLOUR):
            self.wants = "all"
            self.reload_timer.start()
        elif event.HasField("preference") and event.preference.key == MAP:
            self.frames.show_map()

    INSIDE = ("AddItem", "RemoveItem", "Shift", "AddTrack", "RemoveTrack", "RenameTrack", "RenumberTrack", "SetRate")  # changes inside a sequence  # not text

    def touched(self, update):
        """What a project update asks of this bin: "all" (read again whole), "sequences"
        (only its sequences changed inside: its clips are as they were) or "nothing" (an
        edit inside a sequence, and this bin shows none). Anything not surely inside a
        sequence is "all"."""
        if update.reload or not update.updates_json or self.kept is None:
            return "all"
        try:
            steps = json.loads(update.updates_json)
        except ValueError:
            return "all"
        mine = self.kept["ids"]
        for step in steps:
            for ch in step.get("changes") or []:
                if not isinstance(ch, dict) or len(ch) != 1:
                    return "all"
                (kind, body), = ch.items()
                if kind in self.INSIDE:
                    continue
                if kind in ("SetProp", "AddAnnotation", "RemoveAnnotation") and isinstance(body, dict) and (body.get("target") not in mine or body.get("target") in self.kept["sequences"]):
                    continue  # on an item, a track or a sequence (its name, a marker): not on this bin, its clips or the project
                return "all"
        return "sequences" if self.kept["sequences"] else "nothing"

    def columns(self):
        keys = self.view.get(COLUMNS) or START_COLUMNS
        fields = {"field:" + f["key"]: field_column(f) for f in self.fields}
        return [BY_KEY.get(k) or fields[k] for k in keys if k in BY_KEY or k in fields]

    def reload(self):
        e = self.ctx.engine
        try:
            b = e.objects(ids=[self.bin])
            if not b or b[0]["kind"] != BIN:
                self.model.reset([], [])
                if not getattr(self, "said_gone", False):
                    self.ctx.say(TX.tr("bin {bin} is not in the project", bin=self.bin))
                    self.said_gone = True
                return
            self.said_gone = False
            b = b[0]
            self.view = e.view(self.bin).get(self.bin, {})
            self.places = dict(self.view.get(PLACES) or {})
            self.gap = int(e.preferences(SNAP_GAP).get(SNAP_GAP, 8))
            contents = b["props"].get(CONTENTS) or []
            # Only this bin's sequences and the annotations on what it shows: the whole
            # project (102 sequences in a feature project) was read at every reload, after each
            # edit, 1 to 21 s.
            wants, self.wants = self.wants, "all"
            k = self.kept if wants == "sequences" and self.kept is not None and self.kept["contents"] == contents else None
            project = e.project(header=True, sequences=contents if k is None else sorted(k["sequences"]), annotations_of=contents)
            self.fields = project["props"].get(FIELDS) or []
            objects = k["objects"] if k is not None else {o["id"]: o for o in e.objects(ids=contents)} if contents else {}
            sync_titles = getattr(getattr(self.ctx, "_shell", None), "sync_title_files", None)
            if sync_titles and objects:
                try:
                    sync_titles(self.bin, list(objects.values()))
                except Exception as ex:  # noqa: BLE001
                    self.ctx.say(TX.tr("Title files: {problem}", problem=ex))  # never in the way of the bin showing
            sequences = {s["id"]: s for s in project.get("sequences") or [] if s["id"] in set(contents)}
            clips = [i for i in contents if objects.get(i, {}).get("kind") in CLIPS]
            info = k["info"] if k is not None else {c["id"]: c for c in e.clips(clips)} if clips else {}
            marks = e.view(0)
            inside = set(contents)
            parents = {o["props"][SUBCLIP_OF] for o in objects.values() if isinstance(o["props"].get(SUBCLIP_OF), int)}
            parent_names = k["parent_names"] if k is not None else {o["id"]: name_of(o) for o in e.objects(ids=sorted(parents))} if parents else {}
            self.kept = {"contents": list(contents), "objects": objects, "info": info, "parent_names": parent_names, "sequences": set(sequences),
                         "ids": {self.bin, project.get("id"), *contents}}
            anns = {}
            for a in project.get("annotations") or []:
                if a["target"] in inside:
                    anns.setdefault(a["target"], []).append(a)
        except Exception as ex:  # noqa: BLE001
            # Before a project is open (the layout is built at startup before the last
            # project opens), there is nothing to load yet and nothing wrong: the bin is
            # filled when it opens.
            if "no project is open" not in str(ex):
                self.ctx.say(f"bin: {ex}")
            return
        if self.ctx.panel["title"] != name_of(b):
            self.ctx.set_title(name_of(b))
        self.default_colour = clip_colour_pref(e)
        rows = []
        for i in contents:
            if i in objects:
                o = objects[i]
                props = dict(o["props"])
                for k in ("editbrain.mark_in", "editbrain.mark_out"):
                    if k in marks.get(i, {}):
                        props[k] = marks[i][k]
                # What the catalog says of it (online, its size and length): changed (media
                # relinked, found again, ingested again), its picture is asked for again.
                sig = json.dumps(info.get(i, {}), sort_keys=True, default=str)
                if self.clip_sigs.get(i, sig) != sig:
                    self.frames.forget(i, keep_shown=bool(info.get(i, {}).get("online", True)))
                self.clip_sigs[i] = sig
                rows.append({"id": i, "kind": o["kind"], "name": name_of(o), "props": props, "info": info.get(i, {}), "held": held(anns.get(i, [])),
                             "of_name": parent_names.get(o["props"].get(SUBCLIP_OF), "")})
            elif i in sequences:
                s = sequences[i]
                end = max((it["start"] + it["dur"] for t in s["tracks"] for it in t["items"]), default=0)
                # Its small timeline (picture tracks topmost first, then sound), and a
                # signature that changes as it is edited: its picture is asked for again.
                order = sorted(s["tracks"], key=lambda t: (t["kind"] != "Video", -t.get("number", 0) if t["kind"] == "Video" else t.get("number", 0)))
                lanes = [(t["kind"], [(it["start"], it["dur"]) for it in t["items"]]) for t in order][:MAP_LANES]
                sig = hash(json.dumps([[(it["start"], it["dur"], it.get("source_in"), json.dumps(it.get("source"), sort_keys=True)) for it in t["items"]] for t in order]))
                if self.seq_sigs.get(i, sig) != sig:
                    self.frames.forget(i, keep_shown=True)
                self.seq_sigs[i] = sig
                info_s = {"length": end, "rate": s["rate"], "tracks": [t["name"] for t in s["tracks"]], "map": lanes}
                rows.append({"id": i, "kind": "sequence", "name": s["props"].get(NAME) or s["name"], "props": s["props"], "info": info_s,
                             "held": held(anns.get(i, []))})
        if any(k in CHARACTER_COLUMNS for k in self.view.get(COLUMNS) or ()):
            try:
                from editbrain_shell import characters as CH
                CH.bin_rows(e, rows)
            except Exception as ex:  # noqa: BLE001  (a library offline: the columns stay empty)
                self.ctx.say(f"characters: {ex}")
        self.rows_all = rows
        self.arrange(in_place=k is not None)
        if not self.scrolled_back:  # opened again: where it was left
            self.scrolled_back = True
            if self.view.get(SCROLL):
                QtCore.QTimer.singleShot(0, self.scroll_back)
        if self.name_next is not None:
            self.rename_timer.start()

    def arrange(self, in_place=False):
        """The rows sorted, each stack's frames after its top, in its order. `in_place`
        (only its sequences were read again): the same rows in the same order are
        shown as they now are where they are, the list not made afresh."""
        rows = list(self.rows_all)
        ids = {r["id"] for r in rows}
        self.stacks = []
        for st in self.view.get(STACKS) or []:
            m = [i for i in st.get("ids", []) if i in ids and not any(i in t["ids"] for t in self.stacks)]
            if len(m) >= 2:
                self.stacks.append({**st, "ids": m})
        self.stack_of = {i: st for st in self.stacks for i in st["ids"]}
        sort = self.view.get(SORT)
        cols = self.columns()
        if sort:
            c = BY_KEY.get(sort[0]) or next((x for x in cols if x.key == sort[0]), None)
            if c is not None:
                rows.sort(key=c.sort, reverse=bool(sort[1]))
        self.by_id = {r["id"]: r for r in rows}
        out = []
        for r in rows:
            st = self.stack_of.get(r["id"])
            if st is None:
                out.append(r)
            elif st["ids"][0] == r["id"]:
                out.extend(self.by_id[i] for i in st["ids"])
        if in_place and self.model.update(out, cols):
            self.show_mode()
            return
        chosen = self.chosen()
        self.model.reset(out, cols)
        for n, r in enumerate(out):
            st = self.stack_of.get(r["id"])
            self.table.setRowHidden(n, bool(st) and st["ids"][0] != r["id"] and st["ids"][0] not in self.unfolded)
        h = self.table.horizontalHeader()
        widths = self.view.get(WIDTHS) or {}
        h.blockSignals(True)
        for n, c in enumerate(cols):
            h.resizeSection(n, int(widths.get(c.key, 240 if c.key == "name" else 60 if c.key == "color" else 110)))
        h.setSortIndicatorShown(bool(sort))
        if sort:
            n = next((n for n, c in enumerate(cols) if c.key == sort[0]), -1)
            h.setSortIndicator(n, QtCore.Qt.SortOrder.DescendingOrder if sort[1] else QtCore.Qt.SortOrder.AscendingOrder)
        h.blockSignals(False)
        self.select(chosen)
        self.show_mode()

    # Stacks.

    def fold(self, top):
        """A stack's frames shown under it in the list, or folded away."""
        self.unfolded ^= {top}
        self.arrange()

    def set_stacks(self, stacks):
        """Kept in the bin's view. A stack's place is its top frame's; the frames under
        it lose theirs, to take free places again when let out."""
        stacks = [st for st in stacks if len(st["ids"]) >= 2]
        places = dict(self.places)
        for st in stacks:
            top = str(st["ids"][0])
            if top not in places:
                had = next((places[str(i)] for i in st["ids"] if str(i) in places), None)
                if had is not None:
                    places[top] = had
            for i in st["ids"][1:]:
                places.pop(str(i), None)
        if places != self.places:
            self.places = places
            self.set_view(PLACES, places)
        self.set_view(STACKS, stacks)
        self.arrange()

    def reading_order(self, ids):
        rs = self.frames.rects()
        return sorted(ids, key=lambda i: (round(rs[i].y()), rs[i].x()) if i in rs else (1e12, 0))

    # Tidying the frames: places are the bin's view, never in the project's history, so
    # each tidy is an undo step of the shell's own (actions.TidySteps), taken in turn with the
    # project's by Undo and Redo.

    def tidy_refused(self, ids=None, least=1):
        """Why the frames can't be tidied now, or None."""
        if (self.view.get(MODE) or "list") != "frames":
            return TX.tr("Show the bin as frames first")
        if ids is not None and len(ids) < least:
            return TX.tr("Choose {least} or more frames", least=least)
        return None

    def tidy_ids(self, ids=None):
        """The frames of their own among `ids` (a stack's frame as its top), reading order."""
        so = self.stack_of
        tops = [so[i]["ids"][0] if i in so else i for i in (self.chosen() if ids is None else ids)]
        own = set(self.frames.own_frames())
        return self.reading_order([i for i in dict.fromkeys(tops) if i in own])

    def tidy_key(self, by):
        """The sort for column `by` (the project's own fields too), None if there is none."""
        col = BY_KEY.get(by) or next((c for c in self.model.columns if c.key == by), None)
        if col is None:
            return None

        def key(rid):
            v = col.sort(self.by_id[rid])
            return (0, v, "") if isinstance(v, (int, float)) else (1, 0, str(v).lower())
        return key

    def flow(self, ids, x0, y0, across):
        """Places for `ids` in rows of `across` from (x0, y0) pixels, each frame its own
        size, the gap between, each row as tall as its tallest frame."""
        W, g = self.frames.W(), self.gap
        places, x, y, row_h = {}, x0, y0, 0.0
        for n, rid in enumerate(ids):
            if n and n % across == 0:
                x, y, row_h = x0, y + row_h + g, 0.0
            w, h = self.frames.size_of(rid)
            places[str(rid)] = [x / W, y / W]
            x += w + g
            row_h = max(row_h, h)
        return places

    def set_places(self, places, moved, what):
        """The bin's frames at `places`, one undo step; any other frame the moved ones now
        cover takes a free place near them."""
        fv = self.frames
        before = dict(self.places)
        new = fv.rects(places)
        moved = set(moved)
        over = [k for k, r in new.items() if k not in moved and any(new[m].intersects(r) for m in moved if m in new)]
        for k in over:
            places.pop(str(k), None)
        if over:
            fv.place_near = min((new[m] for m in moved if m in new), key=lambda r: (r.y(), r.x()))
        self.places = places
        fv.place_new()  # those moved out of the way placed, so undoing puts them back too
        self.set_view(PLACES, dict(self.places))
        fv.update_extent()
        fv.viewport().update()
        A.TidySteps.of(self.ctx._shell).made(self.ctx.engine, self.bin, PLACES, before, dict(self.places), what)
        self.ctx.say(TX.tr("{what}: {count} frames, {over} moved out of their way", what=TX.tr(what), count=len(moved), over=len(over)) if over else TX.tr("{what}: {count} frames", what=TX.tr(what), count=len(moved)))
        return len(moved)

    def put_places(self, places):
        """The frames at `places` as they are (an undo or redo of a tidy)."""
        self.places = dict(places)
        self.set_view(PLACES, dict(places))
        self.frames.update_extent()
        self.frames.viewport().update()

    def last_tidy(self):
        """The latest tidy of this bin that Undo or Put back as they were can take back."""
        return next((s for s in reversed(A.TidySteps.of(self.ctx._shell).undo) if s["bin"] == self.bin), None)

    def line_up(self, ids, how):
        ids = self.tidy_ids(ids)
        why = self.tidy_refused(ids, 2)
        if why:
            self.ctx.tip(why, self.views)
            return 0
        rs = self.frames.rects()
        x0, y0 = min(rs[i].x() for i in ids), min(rs[i].y() for i in ids)
        across = {"row": len(ids), "column": 1, "grid": math.ceil(math.sqrt(len(ids)))}[how]
        return self.set_places({**self.places, **self.flow(ids, x0, y0, across)}, ids, {"row": TX.tr_later("In a row"), "column": TX.tr_later("In a column"), "grid": TX.tr_later("As a grid")}[how])

    @registry.panel_action("bin.arrange_row", "Line the chosen frames up in a row")
    def arrange_row(self, ids=None):
        """The chosen frames in a row from the group's top-left, in reading order, the gap
        apart. Frames they land on move out of the way; Put back as they were undoes it."""
        return self.line_up(ids, "row")

    @registry.panel_action("bin.arrange_column", "Line the chosen frames up in a column")
    def arrange_column(self, ids=None):
        """The chosen frames in a column from the group's top-left, in reading order."""
        return self.line_up(ids, "column")

    @registry.panel_action("bin.arrange_grid", "Put the chosen frames in a grid")
    def arrange_grid(self, ids=None):
        """The chosen frames in a near-square grid from the group's top-left, in reading
        order."""
        return self.line_up(ids, "grid")

    @registry.panel_action("bin.sort_frames", "Sort the chosen frames among their places")
    def sort_frames(self, by="name", ids=None):
        """The chosen frames sorted by a column (`by`: its key, such as name, start,
        duration, created or color), taking the places they held in reading order, so the
        group keeps its shape."""
        key = self.tidy_key(by)
        if key is None:
            raise RuntimeError(TX.tr("no column {by} to sort by", by=repr(by)))
        ids = self.tidy_ids(ids)
        why = self.tidy_refused(ids, 2)
        if why:
            self.ctx.tip(why, self.views)
            return 0
        spots = [self.places[str(i)] for i in ids]
        order = sorted(ids, key=key)
        return self.set_places({**self.places, **{str(i): list(p) for i, p in zip(order, spots)}}, ids, TX.tr_later("Sorted"))

    def columns_across(self):
        """How many frames across the bin is now: its width in frame places."""
        rs = self.frames.rects()
        return max(1, round(max((r.right() for r in rs.values()), default=0) / (self.frames.W() + self.gap)))

    @registry.panel_action("bin.tidy", "Sort and tidy the whole bin")
    def tidy(self, by=None):
        """Every frame laid out from the bin's top-left with no gaps, as many across as the
        bin is now; sorted by a column (`by`), or with none in the order they are in."""
        key = None if by is None else self.tidy_key(by)
        if by is not None and key is None:
            raise RuntimeError(TX.tr("no column {by} to sort by", by=repr(by)))
        why = self.tidy_refused()
        if why:
            self.ctx.tip(why, self.views)
            return 0
        ids = self.reading_order(self.frames.own_frames())
        if key is not None:
            ids = sorted(ids, key=key)
        g = self.gap
        return self.set_places(self.flow(ids, g, g, self.columns_across()), ids, TX.tr_later("Tidied"))

    @registry.panel_action("bin.straighten", "Straighten the frames onto the grid")
    def straighten(self, ids=None):
        """Each frame (the chosen, or with none chosen every one) put on the nearest place of
        the grid, so their order stays and each moves only a little; where two want one
        place, the first in reading order has it and the other takes the next nearest."""
        why = self.tidy_refused()
        if why:
            self.ctx.tip(why, self.views)
            return 0
        fv = self.frames
        ids = self.tidy_ids(ids) or self.reading_order(fv.own_frames())
        W, g = fv.W(), self.gap
        sw, sh = W + g, W * 9 / 16 + fv.label_h + g
        rs = fv.rects()
        taken = [r for k, r in rs.items() if k not in set(ids)]
        places = dict(self.places)
        for rid in ids:
            r = rs[rid]
            c0, r0 = max(0, round((r.x() - g) / sw)), max(0, round((r.y() - g) / sh))
            best = None
            for ring in range(64):  # the nearest free place, ring by ring out from the nearest
                for dc in range(-ring, ring + 1):
                    for dr in range(-ring, ring + 1):
                        if max(abs(dc), abs(dr)) != ring or c0 + dc < 0 or r0 + dr < 0:
                            continue
                        cand = QtCore.QRectF(g + (c0 + dc) * sw, g + (r0 + dr) * sh, r.width(), r.height())
                        d = (cand.x() - r.x()) ** 2 + (cand.y() - r.y()) ** 2
                        if (best is None or d < best[0]) and not any(t.intersects(cand) for t in taken):
                            best = (d, cand)
                if best is not None:
                    break
            cand = best[1] if best else r
            places[str(rid)] = [cand.x() / W, cand.y() / W]
            taken.append(cand)
        return self.set_places(places, ids, TX.tr_later("Straightened"))

    @registry.panel_action("bin.arrange_back", "Put the frames back as they were before the last tidy")
    def arrange_back(self):
        """The frames' places as they were before the last In a row, In a column, As a grid,
        Sort, Sort and tidy or Straighten in this bin: that tidy undone, whatever was undone
        or done elsewhere since (Undo takes back the latest step, a tidy or an edit)."""
        step = self.last_tidy()
        if step is None:
            self.ctx.tip(TX.tr("Nothing tidied to put back"), self.views)
            return False
        A.TidySteps.of(self.ctx._shell).take_back(step, self.ctx.engine)
        self.put_places(step["before"])
        self.ctx.say(TX.tr("Put back as they were before {what}", what=TX.tr(step['what']).lower()))
        return True

    @registry.panel_action("bin.stack", "Stack the chosen frames")
    def stack(self, ids=None, onto=None):
        """`ids` stacked under `onto` (by default the first of them in reading order);
        stacks among them bring their frames along."""
        ids = list(dict.fromkeys(self.chosen() if ids is None else ids))
        if onto is None:
            if len(ids) < 2:
                self.ctx.tip(TX.tr("Choose two or more frames to stack"), self.views)
                return None
            onto = self.reading_order(ids)[0]
        target = self.stack_of.get(onto)
        base = list(target["ids"]) if target else [onto]
        add = []
        for i in self.reading_order(ids):
            st = self.stack_of.get(i)
            for j in (st["ids"] if st is not None and st is not target and st["ids"][0] == i else [i]):
                if j not in base and j not in add:
                    add.append(j)
        taken = set(base) | set(add)
        stacks = [{**st, "ids": [i for i in st["ids"] if i not in taken]} for st in self.stacks if st is not target]
        new = {"ids": base + add}
        if target and target.get("name"):
            new["name"] = target["name"]
        if target and BB.of(target):
            new[BB.BOARD] = target[BB.BOARD]
        self.set_stacks(stacks + [new])
        return base[0]

    @registry.panel_action("bin.unstack", "Unstack the chosen stacks")
    def unstack(self, ids=None):
        """Unstack the chosen stacks: their frames take free places beside the stack, in its
        order."""
        ids = set(self.chosen() if ids is None else ids)
        gone = [st for st in self.stacks if ids & set(st["ids"])]
        if not gone:
            return 0
        self.frames.place_near = self.frames.rect_of(gone[0]["ids"][0])
        places = dict(self.places)
        for st in gone:
            for i in st["ids"][1:]:
                places.pop(str(i), None)  # fresh places beside it, whatever they had
        if places != self.places:
            self.places = places
            self.set_view(PLACES, places)
        if any(self.frames.open == st["ids"][0] for st in gone):
            self.frames.close_stack()
        self.set_stacks([st for st in self.stacks if st not in gone])
        return len(gone)

    @registry.panel_action("bin.stack_top", "Make the chosen frame its stack's top")
    def stack_top(self, rid=None):
        """Make the chosen frame the top of its stack: the one shown, and the one a
        storyboard edit takes when only the stack is chosen."""
        if rid is None:
            rid = next((i for i in self.chosen() if i in self.stack_of), None)
        if rid is None:
            return False
        return self.reorder(rid, 0)

    def reorder(self, rid, index):
        st = self.stack_of.get(rid)
        if st is None:
            return False
        ids = [i for i in st["ids"] if i != rid]
        ids.insert(max(0, min(index, len(ids))), rid)
        if ids == st["ids"]:
            return False
        if ids[0] != st["ids"][0] and str(st["ids"][0]) in self.places:
            places = dict(self.places)
            places[str(ids[0])] = places.pop(str(st["ids"][0]))  # the new top where the stack is
            self.places = places
            self.set_view(PLACES, places)
            if self.frames.open == st["ids"][0]:
                self.frames.open = ids[0]
        self.set_stacks([{**s, "ids": ids} if s is st else s for s in self.stacks])
        return True

    def take_out(self, rid, at):
        """`rid` out of its stack, to `at` (pixels from the bin's corner)."""
        st = self.stack_of.get(rid)
        if st is None:
            return
        places = dict(self.places)
        rest = [i for i in st["ids"] if i != rid]
        if st["ids"][0] == rid and str(rid) in places:
            places[str(rest[0])] = places[str(rid)]
        W = self.frames.W()
        places[str(rid)] = [at[0] / W, at[1] / W]
        self.places = places
        self.set_view(PLACES, places)
        self.set_stacks([{**s, "ids": rest} if s is st else s for s in self.stacks])

    def name_stack(self, top, name):
        st = self.stack_of.get(top)
        if st is None:
            return
        new = {k: v for k, v in st.items() if k != "name"}
        if name:
            new["name"] = name
        self.set_stacks([new if s is st else s for s in self.stacks])

    def stack_chosen(self, stack=None):
        """The stack `stack` is in (a frame's id), else the first stack among the chosen."""
        if stack is not None:
            return self.stack_of.get(int(stack))
        return next((self.stack_of[i] for i in self.chosen() if i in self.stack_of), None)

    @registry.panel_action("bin.billboard", "Make or change the chosen stack's billboard…")
    def billboard(self, stack=None, text=None, color=None, clip=None):
        """Give the chosen stack (or the one frame `stack` is in) a billboard: a cover
        over it in the frame view, a solid color or the bin frame of one of its own
        clips, with text centered on it, as large as fits on up to three lines. The text
        is the stack's name, so naming the stack changes it. Asked in a window; a
        double-click on an open stack's billboard opens the same window to change it.
        From a script, `color` ("#rrggbb") or `clip` (the id of a clip in the stack)
        makes it without asking, with `text` if given. It is part of your own view of
        the bin, as stacks are. Returns the stack's top frame."""
        st = self.stack_chosen(stack)
        if st is None:
            self.ctx.tip(TX.tr("Choose a stack first"), self.views)
            return None
        if color is None and clip is None:
            names = [(i, self.by_id[i]["name"]) for i in st["ids"] if self.by_id[i]["kind"] == CLIP]
            f = self.frames
            got = BB.ask(self.ctx, self.views.window(), st.get("name") or "", names, BB.of(st),
                         lambda c: f.latest.get(c) or next((img for (i, _), img in f.thumbs.items() if i == c), None),
                         answers=self.ctx._shell.answers)
            if got is None:
                return None
            if got == "remove":
                return self.remove_billboard(st["ids"][0])
            text, color, clip = got["text"], got.get("color"), got.get("clip")
        if color is not None:
            if not QtGui.QColor.isValidColorName(color):
                raise RuntimeError(TX.tr("{color} is not a color: \"#rrggbb\"", color=repr(color)))
            board = {"color": QtGui.QColor(color).name()}
        else:
            if clip is None or int(clip) not in st["ids"]:
                raise RuntimeError(TX.tr("a billboard shows the frame of a clip in its own stack"))
            board = {"clip": int(clip)}
        new = {**st, BB.BOARD: board}
        if text is not None:
            new.pop("name", None)
            if str(text).strip():
                new["name"] = str(text).strip()
        self.set_stacks([new if s is st else s for s in self.stacks])
        self.frames.fetch()
        return st["ids"][0]

    @registry.panel_action("bin.remove_billboard", "Remove the chosen stack's billboard")
    def remove_billboard(self, stack=None):
        """Take the billboard off the chosen stack (or the one frame `stack` is in): it
        shows its top frame again, and keeps its name."""
        st = self.stack_chosen(stack)
        if st is None or not BB.of(st):
            self.ctx.tip(TX.tr("Choose a stack with a billboard first"), self.views)
            return None
        self.set_stacks([{k: v for k, v in st.items() if k != BB.BOARD} if s is st else s for s in self.stacks])
        return st["ids"][0]

    @registry.panel_action("bin.next_take", "Load the next frame of the chosen stack into the source monitor")
    def next_take(self):
        """Load the next frame of the chosen stack into the source monitor without opening
        the stack, choosing it in turn, round from the last to the first: to go through
        takes."""
        return self.step_take(1)

    @registry.panel_action("bin.previous_take", "Load the previous frame of the chosen stack into the source monitor")
    def previous_take(self):
        """Load the previous frame of the chosen stack into the source monitor without
        opening the stack, round from the first to the last."""
        return self.step_take(-1)

    def step_take(self, by):
        """Through the chosen stack's frames without opening it, each into the source
        monitor and chosen in turn: from its top (or, going back, its last), round from
        the last to the first."""
        ids = self.chosen()
        st = next((self.stack_of[i] for i in ids if i in self.stack_of), None)
        if st is None:
            self.ctx.tip(TX.tr("Choose a stack first"), self.views)
            return None
        picked = self.frames.picked
        cur = picked if picked in st["ids"] else next((i for i in ids if i in st["ids"] and i != st["ids"][0]), None)
        n = len(st["ids"])
        k = (0 if by > 0 else n - 1) if cur is None else (st["ids"].index(cur) + by) % n
        rid = st["ids"][k]
        self.select([rid])
        self.frames.picked = rid
        self.load_row(self.by_id[rid])
        self.ctx.say(f"{self.by_id[rid]['name']}: {k + 1} of {n}")
        return rid

    @registry.panel_action("bin.close_stack", "Close the open stack, or a frame's open contents")
    def close_stack(self):
        """Close the open stack, or a frame's open notes, documents or images."""
        return self.frames.close_stack() or self.frames.close_held()

    # Storyboards and subclips.

    def storyboard_order(self):
        """The chosen clips in the order a storyboard edit takes them: as frames, in
        reading order, a stack giving the frames chosen in it in its order (its top if
        only the stack is chosen); as a list, in the list's order."""
        chosen = self.chosen()
        if self.views.currentWidget() is not self.frames:
            ids = [r["id"] for r in self.model.rows if r["id"] in set(chosen)]
        else:
            ids = []
            for unit in self.reading_order([u for u in self.frames.rects() if u in set(chosen) or set(self.stack_of.get(u, {}).get("ids", [])) & set(chosen)]):
                st = self.stack_of.get(unit)
                ids += [i for i in st["ids"] if i in set(chosen)] if st else [unit]
        return [i for i in ids if self.by_id.get(i, {}).get("kind") in CLIPS]

    def storyboard(self, kind, at=None, ids=None):
        ids = self.storyboard_order() if ids is None else ids
        if not ids:
            self.ctx.tip(TX.tr("Choose clips in the bin first"), self.views)
            return
        self.ctx.run("editbrain.storyboard", clips=ids, kind=kind, at=at)

    @registry.panel_action("bin.storyboard_splice", "Splice the chosen clips into the sequence in storyboard order")
    def storyboard_splice(self):
        """Splice the chosen clips into the record monitor's sequence one after another,
        from the record mark in (else the playhead), in storyboard order: as frames,
        reading order, left to right and top to bottom; as a list, the list's order. What
        was there moves later."""
        self.storyboard("insert")

    @registry.panel_action("bin.storyboard_overwrite", "Overwrite the chosen clips into the sequence in storyboard order")
    def storyboard_overwrite(self):
        """Overwrite the chosen clips into the record monitor's sequence one after another,
        from the record mark in (else the playhead), in storyboard order, replacing what
        was there."""
        self.storyboard("overwrite")

    @registry.panel_action("bin.subclip", "Make a subclip of the marked part of a clip")
    def subclip(self, clip=None, place=None):
        """A subclip of the source monitor's clip between its marks (from this bin itself,
        the chosen clip's), into this bin: after the clip if it is here, else at the end;
        `place` (pixels) puts its frame there. Unmarked ends are the clip's own."""
        e = self.ctx.engine
        if clip is None and self.ctx._shell.focused == self.ctx.panel["id"]:
            clip = next((i for i in self.chosen() if self.by_id.get(i, {}).get("kind") == CLIP), None)
            if clip is None:
                self.ctx.tip(TX.tr("Load a clip in the source monitor, or choose one in the bin"), self.views)
                return None
        try:
            got = e.make_subclip(clip or 0, bin=self.bin)  # none named: the source monitor's
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(str(ex), self.views)
            return None
        sub = got["clip"]
        if place is not None:
            W = self.frames.W()
            self.places = {**self.places, str(sub): [place[0] / W, place[1] / W]}
            self.set_view(PLACES, self.places)
        self.ctx.say(TX.tr("Made {name}", name=got['name']))
        return sub

    @registry.panel_action("bin.find_clip", "Choose the clip a subclip came from")
    def find_clip(self):
        """With a subclip chosen, choose the clip it was made from (when it is in this bin)."""
        r = self.by_id.get(next(iter(self.chosen()), None))
        of = (r or {}).get("props", {}).get(SUBCLIP_OF)
        if of is None:
            self.ctx.tip(TX.tr("Choose a subclip first"), self.views)
        elif of not in self.by_id:
            self.ctx.tip(TX.tr("{clip} is not in this bin", clip=r['of_name']) if r['of_name'] else TX.tr("Its clip is not in this bin"), self.views)
        else:
            self.select([of])
        return of

    # What a clip holds: notes, documents, images.

    def item_title(self, r, a):
        props = a.get("props") or {}
        kind = held_kind(a["kind"])
        if kind == NOTE:
            at = "" if props.get(WHOLE) else timecode(r["info"].get("start", 0) + a["start"], _clip_rate(r)) + "  "
            return at + str(props.get(TEXT, ""))[:80]
        if kind == DOCUMENT:
            return props.get(NAME) or doc_name(str(props.get(URL, "")))
        if kind == IMAGE:
            return props.get(NAME) or "image"
        return a["kind"]

    def open_item(self, rid, a):
        """A document in the application it belongs to, an image full size, a note's clip
        in the source monitor at the note."""
        r = self.by_id.get(rid)
        kind, props = held_kind(a["kind"]), a.get("props") or {}
        if kind == DOCUMENT:
            if not QtGui.QDesktopServices.openUrl(QtCore.QUrl(str(props.get(URL, "")))):
                self.ctx.tip(TX.tr("Nothing opens {link}", link=props.get(URL, '')), self.views)
        elif kind == IMAGE:
            img = self.frames.image(props.get(FILE))
            if img is None:
                self.ctx.tip(TX.tr("That image cannot be read"), self.views)
                return
            _, data = self.ctx.engine.file(int(props[FILE]))
            full = QtGui.QImage.fromData(data)
            w = QtWidgets.QLabel()
            w.setWindowTitle(props.get(NAME) or TX.tr("Image"))
            screen = self.views.screen().availableGeometry().size() * 0.8
            w.setPixmap(QtGui.QPixmap.fromImage(full).scaled(screen, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation)
                        if full.width() > screen.width() or full.height() > screen.height() else QtGui.QPixmap.fromImage(full))
            w.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            QtGui.QShortcut(QtGui.QKeySequence("Escape"), w, w.close)  # not text
            self.image_window = w
            w.show()
        elif kind == NOTE and r is not None:
            self.load_row(r)
            if not props.get(WHOLE) and r["kind"] == CLIP:
                num, den = _clip_rate(r)
                self.ctx.engine.seek_frame(a["start"] * num // (FLICKS * den))

    @registry.panel_action("bin.add_note", "Add a note to the chosen clip (at its mark in, if marked)")
    def add_note(self, text=None, rid=None):
        """Add a note to the chosen clip, typed in place: at its mark in if it has one, else
        for the whole clip. The frame's note icon opens its notes."""
        rid = rid if rid is not None else next(iter(self.chosen()), None)
        if rid is None or rid not in self.by_id:
            self.ctx.tip(TX.tr("Choose a clip first"), self.views)
            return None
        if text is None:
            if self.views.currentWidget() is self.frames:
                rr = self.frames.open_rects.get(rid) or self.frames.rect_of(rid)
                if rr is not None:
                    self.frames.ask_text(self.frames.label_rect(rr), "", lambda t: self.add_note(t, rid) if t else None, hint="A note")
                    return None
            text, ok = QtWidgets.QInputDialog.getText(self.table, TX.tr("Note"), TX.tr("A note on {name}:", name=self.by_id[rid]['name']))
            if not ok:
                return None
        text = text.strip()
        if not text:
            return None
        mark_in, _ = self.ctx.engine.marks(rid)
        props = {TEXT: text}
        if mark_in is None:
            props[WHOLE] = True
        return self.ctx.engine.add_annotation(rid, NOTE, mark_in or 0, 0, props, label=TX.tr("Add a note"))

    def edit_note(self, a, text):
        """A note's text changed: one undo step."""
        if not text or text == (a.get("props") or {}).get(TEXT):
            return
        self.ctx.engine.add_annotation(a["target"], a["kind"], a["start"], a["dur"], {**(a.get("props") or {}), TEXT: text}, label=TX.tr("Change a note"), replaces=a["id"])

    def remove_items(self, ids):
        """A clip's notes, pictures and documents taken off it: one undo step."""
        self.ctx.engine.remove_annotation(list(ids), label=TX.tr("Remove {n} from the clip", n=len(ids)))

    def attach(self, rid, urls):
        """Files and links dropped on a clip: images copied into the project, anything
        else linked as a document where it is. One undo step (the engine's Attach)."""
        items = []
        for u in urls:
            path = Path(u.toLocalFile()) if u.isLocalFile() else None
            if path is not None and path.suffix.lower() in IMAGE_TYPES and path.is_file():
                if path.stat().st_size > 64 << 20:  # (the engine refuses it too: not read to be refused)
                    self.ctx.tip(TX.tr("{name} is over 64 MB: link it as a document instead", name=path.name), self.views)
                    continue
                items.append({"name": path.name, "data": path.read_bytes()})
            else:
                items.append({"url": u.toString()})
        if not items:
            return 0
        return len(self.ctx.engine.attach(rid, items))

    @registry.panel_action("bin.rename", "Rename the chosen clip, sequence or stack")
    def rename(self):
        """Type a new name for the chosen clip or sequence in place (a closed stack: the
        stack's own name; empty, it shows its top frame's). With a note chosen in a
        frame's open notes, change the note."""
        if self.frames.held_open is not None:
            a = self.frames.item(self.frames.chosen_items[0]) if len(self.frames.chosen_items) == 1 else None
            if a is not None and a["kind"] == NOTE:
                rr = self.frames.item_rects[a["id"]]
                return self.frames.ask_text(QtCore.QRectF(rr.x(), rr.y(), rr.width(), LABEL_H + 6), str((a.get("props") or {}).get(TEXT, "")),
                                            lambda t: self.edit_note(a, t))
            return None
        ids = self.chosen()
        if not ids:
            return None
        if self.views.currentWidget() is self.frames:
            return self.frames.name(ids[0])
        n = next(n for n, r in enumerate(self.model.rows) if r["id"] == ids[0])
        col = next((k for k, c in enumerate(self.model.columns) if c.key == "name"), 0)
        self.table.setCurrentIndex(self.model.index(n, col))
        self.table.edit(self.model.index(n, col))
        return None

    def chosen(self):
        return [self.model.rows[i.row()]["id"] for i in self.table.selectionModel().selectedRows()] if self.table.selectionModel() else []

    def clip_menu(self, at, rid):
        """A clip's or sequence's right-click: chosen first (with the others chosen, if it
        is one); what can be done to the clips, then to the sequences."""
        if rid not in self.chosen():
            self.select([rid], reveal=False)
        chosen = self.chosen()
        # A multicam clip is a clip here: all that is done to a clip but what needs a
        # file of its own (it has none: its angles' clips do) and making more of it.
        clips = [i for i in chosen if self.by_id.get(i, {}).get("kind") in CLIPS]
        multi = any(self.by_id.get(i, {}).get("kind") == MULTICAM for i in clips)
        seqs = [i for i in chosen if self.by_id.get(i, {}).get("kind") == "sequence"]
        one = len(chosen) == 1
        name = self.by_id.get(rid, {}).get("name", "")
        if not clips and not seqs:
            return
        heading = ((f"Multicam · {name}" if multi else f"Clip · {name}") if clips else f"Sequence · {name}") if one else f"{len(chosen)} chosen"
        hs = SH.holds(self.ctx._shell)
        theirs = hs.holder(rid) if one and seqs else None  # a sequence someone else has
        locked = self.locked_why()
        if theirs is not None:
            heading = TX.tr("Sequence · {name} · {user} has it", name=name, user=theirs.user)
        m = M.Menu(self.ctx, "bin.row", heading, help="panel/bin", thing={"ids": chosen}, parent=self.views)
        if theirs is not None:
            m.command("bin.load_source", TX.tr("Open in the source monitor"))
            m.command("sharing.duplicate_mine", oid=rid)
            m.command("sharing.ask", TX.tr("Ask {user} for it", user=theirs.user), oid=rid)
            if theirs.stale:
                m.command("sharing.take_over", TX.tr("Take over…"), oid=rid)
            m.command("bin.compare", TX.tr("Compare…"), why=C.why_not([self.by_id[i] for i in seqs]))
            m.sep()
            m.command("bin.load", TX.tr("Load in the timeline"), why=TX.tr("{user} has it", user=theirs.user))
            m.command("bin.rename", TX.tr("Rename"), why=TX.tr("{user} has it", user=theirs.user))
        else:
            m.command("bin.load", TX.tr("Load in its monitor"), why=None if one else TX.tr("choose one"))
            m.command("bin.rename", TX.tr("Rename"), why=locked or (None if one else TX.tr("choose one")))
        if seqs and theirs is None:
            m.command("bin.load_source", TX.tr("Load in the source monitor"), why=None if one else TX.tr("choose one"))
        # Grouped by subject: what is done most up
        # top, then a submenu each for the clip, the sequence, sorting and arranging.
        m.sep()
        spec = {}
        if clips:
            spec = (self.by_id.get(clips[0], {}).get("props") or {}).get("editbrain.title") or {}
            if not multi:
                m.command("bin.subclip", TX.tr("Subclip from the marks"), why=locked or (None if len(clips) == 1 and one else TX.tr("choose one clip")))
            if any((self.by_id.get(c, {}).get("props") or {}).get("editbrain.subclip_of") for c in clips):
                m.command("bin.find_clip", TX.tr("Choose the clip it came from"))
            if not multi:  # sound put to picture, and a multicam made: of clips, not of a multicam
                two = None if len(clips) >= 2 else TX.tr("choose two or more clips")
                sy = m.sub(TX.tr("Sync"), help="panel/sync")
                sy.command("sync.by_waveform", TX.tr("By waveform"), clips=clips, why=None if len(clips) >= 2 else TX.tr("choose clips with picture and the sound recorded with them"))
                sy.command("sync.by_timecode", TX.tr("By timecode"), clips=clips, why=None if len(clips) >= 2 else TX.tr("choose clips with picture and the sound recorded with them"))
                sy.command("sync.by_marks", TX.tr("By marks"), clips=clips, why=None if len(clips) == 2 else TX.tr("choose a picture clip and a sound clip, each marked in at the sync point"))
                sy.command("sync.mode", TX.tr("Sync mode"), checked=SM.state(self.ctx._shell) is not None)
                sy.command("sync.clips", TX.tr("Sync panel…"), clips=clips)
                mc = m.sub(TX.tr("Multicam"), help="panel/sync")
                mc.command("multicam.make_by_waveform", TX.tr("By waveform"), clips=clips, why=two)
                mc.command("multicam.make_by_timecode", TX.tr("By timecode"), clips=clips, why=two)
                mc.command("multicam.make_by_in", TX.tr("By in marks"), clips=clips, why=two)
                mc.command("multicam.make_by_out", TX.tr("By out marks"), clips=clips, why=two)
            cut = m.sub(TX.tr("Cut into the sequence"), help="task/cutting")
            cut.command("bin.storyboard_splice", TX.tr("Splice in, in storyboard order"))
            cut.command("bin.storyboard_overwrite", TX.tr("Overwrite, in storyboard order"))
            st = m.sub(TX.tr("Stack"))
            st.command("bin.stack", TX.tr("Stack the chosen"), why=None if len(chosen) > 1 else TX.tr("choose two or more frames"))
            st.command("bin.unstack", TX.tr("Unstack"), why=None if any(i in self.stack_of for i in chosen) else TX.tr("not a stack"))
            st.command("bin.stack_top", TX.tr("Put on top"), why=None if one and rid in self.stack_of else TX.tr("choose one frame of a stack"))
            board = BB.of(self.stack_of.get(rid))
            st.command("bin.billboard", TX.tr("Change billboard…") if board else TX.tr("Make billboard…"), why=None if rid in self.stack_of else TX.tr("not a stack"))
            st.command("bin.remove_billboard", TX.tr("Remove billboard"), why=None if board else TX.tr("it has no billboard"))
            st.sep()
            st.command("bin.next_take", TX.tr("Next take"))
            st.command("bin.previous_take", TX.tr("Previous take"))
            if len(clips) == 1 and "fill" in spec:
                m.command("title.edit", TX.tr("Color…"), target=clips[0])
            else:
                self.colour_menu(m.sub(TX.tr("Color")), clips)
            cl = m.sub(TX.tr("Clip"))
            cl.command("bin.add_note", TX.tr("Add a note"), why=locked or (None if one else TX.tr("choose one")))
            cl.command("bin.thumbnail_to_in", TX.tr("Set thumbnail by in mark"), why=locked)
            cl.command("bin.thumbnails_to_middle", TX.tr("Set thumbnail to the middle"), why=locked)
            if not ("fill" in spec and len(clips) == 1) and not multi:
                cl.sep()
                cl.command("clip.colour", clips=clips)
                cl.command("clip.gain", clips=clips)
                cl.command("clip.sound_tracks", TX.tr("Sound tracks that play…"), clips=clips)
                channels.add_menu(cl, self.ctx, clips)
                alpha.add_menu(cl, [self.by_id[c]["info"] for c in clips])
                made_by = self.by_id[clips[0]]["props"].get(SHOT_SCRIPT) if len(clips) == 1 else None
                if isinstance(made_by, dict):
                    cl.sep()
                    cl.command("shot.open_script", TX.tr("Open its script in Nuke") if made_by.get("app") == "nuke" else TX.tr("Open its script in Fusion"), clip=clips[0])
                    cl.command("shot.keep_script", clip=clips[0])
        else:
            m.command("bin.add_note", TX.tr("Add a note"), why=locked or (None if one else TX.tr("choose one")))
        if seqs:
            q = m.sub(TX.tr("Sequence"), help="task/cutting")
            if theirs is None:
                q.command("bin.duplicate", TX.tr("Duplicate (a new version)"), why=locked)
                if one:
                    q.command("sharing.duplicate_mine", oid=rid)
                q.command("bin.compare", TX.tr("Compare…"), why=C.why_not([self.by_id[i] for i in seqs]))
                q.sep()
            q.command("editbrain.sequence_settings")
            q.command("editbrain.match_sequence_to_clip", TX.tr("Match it to a clip"))
        m.sep()
        self.sort_menu(m.sub(TX.tr("Sort")), chosen)
        self.arrange_menu(m.sub(TX.tr("Arrange")), chosen)
        m.sep()
        m.command("bin.delete", TX.tr("Delete…"), why=locked)
        m.command("bin.remove", TX.tr("Take out of the bin"), why=locked)
        self.new_menu(m)
        m.exec(at)

    def empty_menu(self, at):
        """A right-click on no clip: what can be made here, and how the bin shows."""
        m = M.Menu(self.ctx, "bin.empty", self.ctx.panel.get("title") or TX.tr("Bin"), help="panel/bin", parent=self.views, own=True)
        if self.frames.open is not None or self.frames.held_open is not None:
            m.command("bin.close_stack", TX.tr("Close the open stack") if self.frames.open is not None else TX.tr("Close what the frame holds"))
            m.sep()
        m.command("bin.select_all")
        m.command("bin.ingest", TX.tr("Ingest files into the bin…"))
        m.sep()
        frames = (self.view.get(MODE) or "list") == "frames"
        v = m.sub(TX.tr("View"))
        v.command("bin.show_list", TX.tr("Show as a list"), checked=not frames)
        v.command("bin.show_frames", TX.tr("Show as frames"), checked=frames)
        if frames:
            v.command("bin.toggle_map", TX.tr("The bin map"), checked=map_pref(self.ctx.engine)["on"])
        v.sep()
        v.command("bin.new_field", TX.tr("New field…"))
        self.tidy_menu(m.sub(TX.tr("Sort and tidy")))
        a = m.sub(TX.tr("Arrange"))
        a.command("bin.straighten", TX.tr("Straighten"), why=self.tidy_refused())
        a.command("bin.arrange_back", TX.tr("Put back as they were"), why=self.tidy_refused() or (None if self.last_tidy() is not None else TX.tr("nothing tidied yet")))
        self.new_menu(m)
        m.exec(at)

    def sort_menu(self, m, chosen):
        """The chosen frames sorted among their places by a column; or the whole bin."""
        why = self.tidy_refused(self.tidy_ids(chosen), 2)
        by = m.sub(TX.tr("Chosen frames by"))
        for c in self.model.columns:
            by.command("bin.sort_frames", c.shown(), why=why, by=c.key)
        self.tidy_menu(m.sub(TX.tr("Whole bin")))

    def arrange_menu(self, m, chosen):
        """Lining the chosen frames up, straightening them, or back as they were."""
        why = self.tidy_refused(self.tidy_ids(chosen), 2)
        m.command("bin.arrange_row", TX.tr("In a row"), why=why)
        m.command("bin.arrange_column", TX.tr("In a column"), why=why)
        m.command("bin.arrange_grid", TX.tr("As a grid"), why=why)
        m.sep()
        m.command("bin.straighten", TX.tr("Straighten"), why=self.tidy_refused())
        m.command("bin.arrange_back", TX.tr("Put back as they were"), why=self.tidy_refused() or (None if self.last_tidy() is not None else TX.tr("nothing tidied yet")))

    def tidy_menu(self, m):
        """The whole bin laid out again: in its order, or sorted by a column."""
        why = self.tidy_refused()
        m.command("bin.tidy", TX.tr("In their present order"), why=why)
        m.sep()
        for c in self.model.columns:
            m.command("bin.tidy", TX.tr("By {column}", column=c.shown().lower() if c.key in BY_KEY else c.title), why=why, by=c.key)

    def new_menu(self, m):
        sub = m.sub(TX.tr("New"))
        sub.command("editbrain.new_sequence", TX.tr("Sequence…"))
        sub.sep()
        sub.command("media.new_colour", TX.tr("Color…"))
        for _, name, text in GE.KINDS_MADE:
            sub.command(name, text)
        sub.sep()
        sub.command("particles.new", TX.tr("Particles…"))  # in this bin (the one used last), as the Bin menu's

    @registry.panel_action("bin.compare", "Compare the chosen versions")
    def compare(self, ids=None):
        """The Compare page with the chosen sequences: two versions of one, the older as A;
        two versions of each of several reels; or three, the third the one both others
        were made from (three-way). Their changes are watched one by one and taken into a
        result, a new version of A beside it here."""
        seqs = [i for i in (self.chosen() if ids is None else ids) if self.by_id.get(i, {}).get("kind") == "sequence"]
        why = C.why_not([self.by_id[i] for i in seqs])
        if why:
            self.ctx.tip(why, self.views)
            return
        self.ctx.run("compare.open", ids=seqs, bin=self.bin)

    @registry.panel_action("bin.duplicate", "Duplicate the chosen sequences as new versions")
    def duplicate(self, ids=None):
        """A new version of each chosen sequence, beside it in the bin: a copy of the same
        family, its items keeping their origins, so versions can be compared and merged
        whatever they are called. Named with the next version number ("Reel 2 v3"); with
        one, its name is open to type at once. One undo step."""
        seqs = [i for i in (self.chosen() if ids is None else ids) if self.by_id.get(i, {}).get("kind") == "sequence"]
        if not seqs:
            self.ctx.tip(TX.tr("Choose a sequence to duplicate"), self.views)
            return []
        try:
            made = self.ctx.engine.new_versions(seqs, bin=self.bin)["made"]
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"duplicate: {ex}")
            return []
        self.frames.place_near = self.frames.rect_of(seqs[0])
        self.name_next = made[0] if len(made) == 1 else None  # its name opened once the engine's change has reloaded the bin
        self.reload()
        self.select(made)
        self.rename_timer.start()
        return made

    def name_made(self):
        """A version just made, chosen with its name open to type, after the reloads its
        making brings (each would close the editor)."""
        rid, self.name_next = self.name_next, None
        if rid is not None and rid in self.by_id:
            self.select([rid])
            self.rename()

    def select(self, ids, reveal=True):
        """Choose `ids`. `reveal`: the first of them is brought into view, in the list and
        among the frames. Not for what the pointer chose (a click, a band): that is in
        view under it already, and moving it there would move what was clicked from
        under the pointer (and, among the frames, read as dragging it)."""
        sm = self.table.selectionModel()
        if sm is None:
            return
        sm.clear()
        F = QtCore.QItemSelectionModel.SelectionFlag
        first = None
        for n, r in enumerate(self.model.rows):
            if r["id"] in ids:
                sm.select(self.model.index(n, 0), F.Select | F.Rows)
                if first is None:
                    first = (n, r["id"])
        if first is None or not reveal:
            return
        # The first of them brought into view, in the list and among the frames: chosen
        # far down a long bin it was not seen (Find the clip's bin).
        self.table.scrollTo(self.model.index(first[0], 0), QtWidgets.QAbstractItemView.ScrollHint.PositionAtCenter)
        try:
            r = self.frames.rect_of(first[1])
            if r is not None and self.views.currentWidget() is self.frames:
                vp = self.frames.viewport()
                vb, hb = self.frames.verticalScrollBar(), self.frames.horizontalScrollBar()
                vb.setValue(int(r.center().y() - vp.height() / 2))
                hb.setValue(int(r.center().x() - vp.width() / 2))
        except Exception:  # noqa: BLE001  (a frame not placed yet: the list has it)
            pass

    # How it was left: its view.

    def set_view(self, key, value=None, remove=False):
        """Kept at once here as well, so a second change before the engine's event builds
        on the first."""
        if remove:
            self.view.pop(key, None)
        else:
            self.view[key] = value
        self.ctx.engine.set_view(self.bin, key, value, remove=remove)

    def keep_columns(self):
        h = self.table.horizontalHeader()
        cols = self.model.columns
        order = [cols[h.logicalIndex(v)].key for v in range(h.count())]
        widths = {cols[n].key: h.sectionSize(n) for n in range(len(cols))}
        if order != [c.key for c in cols]:
            # The order is the bin's from here: the header put back as it was made, or the
            # dragged column moves again when the columns come back in their new order.
            h.blockSignals(True)
            for n in range(h.count()):
                h.moveSection(h.visualIndex(n), n)
            h.blockSignals(False)
            self.set_view(COLUMNS, order)
            self.model.reset(self.model.rows, self.columns())
        if widths != (self.view.get(WIDTHS) or {}):
            self.set_view(WIDTHS, {**(self.view.get(WIDTHS) or {}), **widths})

    def sort_by(self, n):
        key = self.model.columns[n].key
        was = self.view.get(SORT)
        down = bool(was and was[0] == key and not was[1])
        self.set_view(SORT, [key, down])

    def header_menu(self, pos):
        from editbrain_shell import menus as M
        h = self.table.horizontalHeader()
        n = h.logicalIndexAt(pos)
        col = self.model.columns[n] if 0 <= n < len(self.model.columns) else None
        m = M.Menu(self.ctx, "bin.columns", TX.tr("Column · {column}", column=col.shown()) if col else TX.tr("Columns"), help="panel/bin", thing={"column": col.key if col else None}, parent=h)
        shown = [c.key for c in self.model.columns]
        was = self.view.get(SORT)
        if col is not None:
            # The heading clicked first: its own sort, and hiding it.
            m.do(TX.tr("Sort by this column"), lambda: self.set_view(SORT, [col.key, False]), checked=bool(was and was[0] == col.key and not was[1]))
            m.do(TX.tr("Sort by it, last first"), lambda: self.set_view(SORT, [col.key, True]), checked=bool(was and was[0] == col.key and was[1]))
            m.do(TX.tr("Hide this column"), lambda: self.show_column(col.key, False), why=None if len(shown) > 1 else TX.tr("the only column showing"))
        if was:
            m.do(TX.tr("Unsorted"), lambda: self.set_view(SORT, remove=True))
        m.section(TX.tr("Columns"))
        every = BUILT_IN + [field_column(f) for f in self.fields]
        for c in every:
            m.do(c.shown(), lambda k=c.key, on=c.key not in shown: self.show_column(k, on), checked=c.key in shown)
        m.sep()
        m.command("bin.new_field", TX.tr("New field…"))
        m.exec(h.mapToGlobal(pos))

    def show_column(self, key, on):
        keys = [c.key for c in self.columns()]  # as last set, though not yet shown
        keys = keys + [key] if on and key not in keys else [k for k in keys if k != key] if not on else keys
        self.set_view(COLUMNS, keys)

    @registry.panel_action("bin.new_field", "New field (a bin column of the project's own)")
    def new_field(self, name=None):
        """A new column of the project's own (a field) for every bin, to type into for each
        clip: scene, take, rating, anything."""
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.table, TX.tr("New field"), TX.tr("The field's name:"))
            if not ok:
                return None
        name = name.strip()
        if not name:
            return None
        key = "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_") or "field"
        have = {f["key"] for f in self.fields}
        base, n = key, 2
        while key in have:
            key, n = f"{base}_{n}", n + 1
        e = self.ctx.engine
        e.set_property(e.project(header=True)["id"], FIELDS, [*self.fields, {"key": key, "name": name}])
        self.fields = [*self.fields, {"key": key, "name": name}]
        self.show_column("field:" + key, True)
        return key

    # What it does.

    def load_row(self, r, source=None):
        """A clip into the source monitor, a sequence into the record monitor (with Alt
        held, or `source`, into the source monitor, to cut from); a title clip into the
        source monitor to edit, with the Title tab."""
        e = self.ctx.engine
        sh = self.ctx._shell
        if SM.state(sh) is not None and SM.double_click(A.Context(sh, self.ctx._host.panel), r):  # Sync mode takes it
            return
        if source is None:
            source = bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.AltModifier)
        spec = (r.get("props") or {}).get("editbrain.title") or {}
        if (r.get("info") or {}).get("title") and not any(k in spec for k in ("matte", "bars", "leader")):
            self.ctx.run("title.edit", target=r["id"])
            return
        theirs = SH.holds(self.ctx._shell).holder(r["id"]) if r["kind"] == "sequence" else None
        if theirs is not None and not source:
            source = True
            self.ctx.tip(TX.tr("{name} is {held}: in the source monitor, to cut from. To change it, duplicate it into a bin of yours", name=r['name'], held=SH.held_text(theirs)), self.views)
        try:
            if r["kind"] == "sequence" and source:
                if r["id"] == self.ctx.monitors["record"].sequence:
                    raise RuntimeError(TX.tr("it is in the record monitor: a sequence can't be cut into itself"))
                e.set_monitor("source")
                e.play_sequence(r["id"])
            elif r["kind"] == "sequence":
                e.set_monitor("record")
                e.play_sequence(r["id"])
            else:
                e.set_monitor("source")
                # At its mark in, if it has one: where it was last being looked at.
                e.play_clip(r["id"], start_at=max(int((r.get("props") or {}).get("editbrain.mark_in") or 0), 0))
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(f"{r['name']}: {ex}", self.table)

    @registry.panel_action("bin.load_source", "Load the chosen sequence into the source monitor")
    def load_source(self, rid=None):
        """The chosen sequence into the source monitor, to mark and cut from into the one in
        the record monitor: its pieces go in, each its own item (also Alt+double-click)."""
        rid = rid or next((i for i in self.chosen() if self.by_id.get(i, {}).get("kind") == "sequence"), None)
        if rid is None:
            self.ctx.tip(TX.tr("Choose a sequence"), self.views)
            return False
        self.load_row(self.by_id[rid], source=True)
        return True

    @registry.panel_action("bin.load", "Load the chosen clip or sequence into its monitor")
    def load_chosen(self):
        """Load the chosen clip into the source monitor, or the sequence into the record
        monitor, at its start, ready to play; the keys go to the timeline, the source
        monitor still active, so I, O and the arrows act on it. On a closed stack
        (frames), open it first."""
        if self.frames.held_open is not None:
            a = self.frames.item(self.frames.chosen_items[0]) if self.frames.chosen_items else None
            if a is not None:
                self.open_item(self.frames.held_open[0], a)
            return
        ids = self.chosen()
        if (self.views.currentWidget() is self.frames and len(ids) == 1 and self.frames.open is None and self.frames.top_of(ids[0])
                and self.frames.picked != ids[0]):  # a closed stack opens; a frame chosen from inside it loads
            self.frames.open_stack(ids[0])
            return
        rows = [r for r in self.model.rows if r["id"] in set(ids)]
        if rows:
            self.load_row(rows[0])
            if rows[0]["kind"] != "sequence":
                # Loaded, it is time to edit: the keys to the timeline, the source monitor
                # still the one marked and stepped.
                self.ctx.run("shell.go_to_timeline", keep_monitor=True)

    def move_choice(self, dx, dy, more=False):
        """The arrows: the choice to the next thing that way, the nearest frame in the
        frame view (an open stack's frames among them), the next row in the list; with
        `more`, added to what is chosen."""
        chosen = self.chosen()
        if self.views.currentWidget() is not self.frames:
            if not dy:
                return
            sm, rows = self.table.selectionModel(), self.model.rows
            cur = self.table.currentIndex().row() if self.table.currentIndex().isValid() else -1
            n = cur
            while True:
                n += dy
                if not 0 <= n < len(rows):
                    return
                if not self.table.isRowHidden(n):
                    break
            F = QtCore.QItemSelectionModel.SelectionFlag
            ix = self.model.index(n, 0)
            sm.setCurrentIndex(ix, (F.Select if more else F.ClearAndSelect) | F.Rows)
            self.table.scrollTo(ix)
            return
        fv = self.frames
        rs = dict(fv.rects())
        if fv.open is not None:
            fv.layout_open()
            rs.update(fv.open_rects)
        if not rs:
            return
        unit = lambda i: i if i in rs else (self.stack_of.get(i, {}).get("ids") or [i])[0]  # noqa: E731
        at = fv.picked if fv.picked in rs else next((unit(i) for i in reversed(chosen) if unit(i) in rs), None)
        if at is None:
            to = self.reading_order(list(rs))[0] if self.reading_order(list(rs)) else next(iter(rs))
        else:
            c, best = rs[at].center(), None
            for u, r in rs.items():
                d = r.center() - c
                along = d.x() * dx + d.y() * dy
                if u == at or along <= 1:
                    continue
                score = along + 2 * (abs(d.y()) if dx else abs(d.x()))
                if best is None or score < best[0]:
                    best = (score, u)
            if best is None:
                return
            to = best[1]
        inside = fv.open is not None and to in fv.open_rects and to != fv.open
        fv.picked = to if inside else None
        self.select(chosen + [to] if more and to not in chosen else [to])
        r = rs[to]
        sh = fv.shown()
        h, v = fv.horizontalScrollBar(), fv.verticalScrollBar()
        if r.left() < sh.left() or r.right() > sh.right():
            h.setValue(int(r.left() - 8 if r.left() < sh.left() else r.right() - sh.width() + 8))
        if r.top() < sh.top() or r.bottom() > sh.bottom():
            v.setValue(int(r.top() - 8 if r.top() < sh.top() else r.bottom() - sh.height() + 8))
        fv.viewport().update()

    @registry.panel_action("bin.choose_left", "Choose the next thing to the left", repeat=True)
    def choose_left(self):
        """Choose the next thing to the left: the nearest frame that way, as frames (an open
        stack's frames among them). Held down, it keeps going."""
        self.move_choice(-1, 0)

    @registry.panel_action("bin.choose_right", "Choose the next thing to the right", repeat=True)
    def choose_right(self):
        """Choose the next thing to the right: the nearest frame that way, as frames (an
        open stack's frames among them). Held down, it keeps going."""
        self.move_choice(1, 0)

    @registry.panel_action("bin.choose_up", "Choose the next thing up", repeat=True)
    def choose_up(self):
        """Choose the next thing up: as frames, the nearest frame that way (an open stack's
        frames among them); as a list, the next row (up only). Held down, it keeps going."""
        self.move_choice(0, -1)

    @registry.panel_action("bin.choose_down", "Choose the next thing down", repeat=True)
    def choose_down(self):
        """Choose the next thing down: as frames, the nearest frame that way (an open
        stack's frames among them); as a list, the next row (down only). Held down, it
        keeps going."""
        self.move_choice(0, 1)

    @registry.panel_action("bin.choose_left_more", "Add the next thing to the left to the choice", repeat=True)
    def choose_left_more(self):
        """Add the next thing to the left to what is chosen, as the plain arrow would choose
        it."""
        self.move_choice(-1, 0, more=True)

    @registry.panel_action("bin.choose_right_more", "Add the next thing to the right to the choice", repeat=True)
    def choose_right_more(self):
        """Add the next thing to the right to what is chosen, as the plain arrow would
        choose it."""
        self.move_choice(1, 0, more=True)

    @registry.panel_action("bin.choose_up_more", "Add the next thing up to the choice", repeat=True)
    def choose_up_more(self):
        """Add the next thing up to what is chosen, as the plain arrow would choose it."""
        self.move_choice(0, -1, more=True)

    @registry.panel_action("bin.choose_down_more", "Add the next thing down to the choice", repeat=True)
    def choose_down_more(self):
        """Add the next thing down to what is chosen, as the plain arrow would choose it."""
        self.move_choice(0, 1, more=True)

    @registry.panel_action("bin.select_all", "Select everything in the bin")
    def select_all(self):
        """Choose everything in the bin."""
        self.table.selectAll()

    @registry.panel_action("bin.remove", "Take the chosen clips and sequences out of the bin")
    def remove(self):
        """Out of this bin only: they stay in the project and in any other bin."""
        if self.frames.held_open is not None and self.frames.chosen_items:
            self.remove_items(list(self.frames.chosen_items))
            self.frames.chosen_items = []
            return
        ids = set(self.chosen())
        if not ids:
            return
        frames = self.views.currentWidget() is self.frames
        for i in list(ids):
            st = self.stack_of.get(i)
            if st and st["ids"][0] == i and (self.frames.open != i if frames else i not in self.unfolded):
                ids |= set(st["ids"])  # a closed stack goes whole
        self.ctx.engine.take_out_of_bin(self.bin, sorted(ids))

    @registry.panel_action("bin.delete", "Delete the chosen clips and sequences")
    def delete(self, ids=None, ask=True):
        """Delete the chosen clips and sequences from the project, asking first (taking them only out of the bin left them
        in the project unseen, still holding their media). One also in another bin is only
        taken out of this one, and said so. A sequence goes with its items, so a clip only
        it plays can go with it; a clip another sequence plays is refused, naming it. One
        undo step. Take out of the bin (the right-click) takes out only. With a clip's notes
        or other held things open and some chosen, those are removed instead, unasked (one
        undo step), as Delete did before it deleted clips."""
        if ids is None and self.frames.held_open is not None and self.frames.chosen_items:
            self.remove_items(list(self.frames.chosen_items))
            self.frames.chosen_items = []
            return
        if ids is None:
            ids = set(self.chosen())
            for i in list(ids):
                st = self.stack_of.get(i)
                if st and st["ids"][0] == i:
                    ids |= set(st["ids"])  # a stack goes whole
        ids = [i for i in ids]
        if not ids:
            return
        e = self.ctx.engine
        try:
            plan = e.delete_from_bin(self.bin, ids, dry_run=True)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Nothing deleted: {problem}", problem=ex))
            return
        go, out_only, what = plan["deleted"], plan["taken_out"], plan["what"]
        if ask and go:
            text = TX.tr("Delete {what}? Undo brings them back.", what=what)
            if out_only:
                text += " " + TX.trn("{n} more is in another bin too: only taken out of this one.", "{n} more are in another bin too: only taken out of this one.", len(out_only))
            if self.ctx.ask(text, {"delete": TX.tr("Delete")}) != "delete":
                return
        try:
            done = e.delete_from_bin(self.bin, ids)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Nothing deleted: {problem}", problem=ex))
            return
        go, out_only, what = done["deleted"], done["taken_out"], done["what"]
        said = TX.tr("Deleted {what}", what=what) if go else ""
        if out_only:
            said += ("; " if said else "") + TX.tr("{count} taken out of this bin (in another bin too)", count=len(out_only))
        self.ctx.say(said)
        return {"deleted": go, "taken_out": out_only, "had": done["had"]}

    def add(self, ids):
        """Clips and sequences into this bin (each once), at the end."""
        self.ctx.engine.put_in_bin(self.bin, ids)

    # Files dropped in.

    def can_take(self, m):
        return takes(m)

    def take(self, m):
        """What is dropped on the bin or its tab: files ingested (each a clip here once
        ready), clips and sequences added, media from the Project media tab made clips here."""
        if m.hasFormat(MEDIA_MIME):
            self.add_media(json.loads(bytes(m.data(MEDIA_MIME)).decode()))
        elif m.hasUrls():
            # Started after the drop, never inside it (a question asked inside a drop from
            # the file manager can leave it half done).
            from editbrain_shell import drops
            paths, why = drops.paths(m)
            if not paths:
                self.ctx.say(TX.tr("Nothing ingested: {why}", why=why))
                return
            drops.later(self.ingest, paths)
        elif m.hasFormat(MIME):
            self.add([int(i) for i in json.loads(bytes(m.data(MIME)).decode())])

    def add_media(self, items):
        """A clip of each media file ({"key", "name"}) into this bin, as one undo step."""
        if not items:
            return []
        try:
            ids = self.ctx.engine.put_in_bin(self.bin, media=[{"key": it["key"], "name": it["name"]} for it in items])["made"]
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"clips: {ex}")
            return []
        self.ctx.say(TX.trn("{n} clip made in {bin}", "{n} clips made in {bin}", len(ids), bin=self.ctx._host.panel['title']))
        return ids

    def library(self):
        """The library dropped files go into: the one kept as a preference, else "" for the
        project's own (the engine makes it on first ingest)."""
        return self.ctx.engine.preferences(INGEST_LIBRARY).get(INGEST_LIBRARY) or ""

    @registry.panel_action("bin.paste_files", "Ingest the files copied in the file manager into the bin")
    def paste_files(self):
        """Files or folders copied in the file manager (Ctrl+C in Files) ingested into the
        bin, as a drop does."""
        from editbrain_shell import drops
        mime = QtWidgets.QApplication.clipboard().mimeData()
        paths, why = drops.paths(mime) if mime is not None else ([], TX.tr("the clipboard is empty"))
        paths = [p for p in paths if os.path.exists(p)]
        if not paths:
            self.ctx.say(TX.tr("Nothing to ingest: copy files or folders in the file manager first ({why})", why=why or TX.tr("none on this machine")))
            return
        drops.later(lambda: self.ingest(paths=paths))

    @registry.panel_action("bin.ingest", "Ingest files into the bin")
    def ingest(self, paths=None):
        """Choose files to ingest into the project's library: each becomes a clip in this
        bin once it is ready. Dropping files on the bin does the same. One the library has
        already asks first: use the one there, or ingest it again, replacing it; with ingest
        paused, whether to resume it. A project with no library yet makes it in the media
        location (asked which when there are several)."""
        if paths is None:
            from editbrain_shell import choosers as CH
            paths = CH.files(self.ctx._shell, TX.tr("Ingest into the bin"), over=self.table)
        paths = [p for p in paths or [] if p]
        if not paths:
            self.ctx.say(TX.tr("Nothing ingested: no file was given"))
            return []
        lib = self.library()
        location = "" if lib else choose_location(self.ctx, self.table)  # the project's own library: made where?
        if location is None:
            return []
        from editbrain_shell import words as _W
        if not _W.ask_transcription(self.ctx):
            return []
        plan = ingest_plan(self.ctx, paths)
        copy = ask_originals(self.ctx, paths, plan)
        if copy is None:
            return []
        resume = ask_resume(self.ctx)
        try:
            jobs = ask_there(self.ctx, lambda **how: self.ctx.engine.ingest(lib, paths, location=location, copy=copy, bin_id=self.bin, resume=resume, **how))
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(f"ingest: {ex}", self.table)
            return []
        there = [os.path.basename(j["source"]) for j in jobs if j["state"] == "done"]
        new = len(jobs) - len(there)
        said = (TX.trn("Ingesting {n} file into {library}", "Ingesting {n} files into {library}", new, library=lib) if lib else
                TX.trn("Ingesting {n} file into the project's library", "Ingesting {n} files into the project's library", new)) if new else ""
        if there:  # never ingested twice: the clips are made of what is there
            names = ", ".join(there[:3]) + (f" and {len(there) - 3} more" if len(there) > 3 else "")
            said += ("; " if said else "") + (TX.tr("already in the library, not ingested again (clips made of them): {names}", names=names) if new else
                                              TX.tr("Already in the library, not ingested again (clips made of them): {names}", names=names))
        first = copied_first_words(plan) if new else ""
        if first:
            said += ("; " if said else "") + first[0].lower() + first[1:]
        self.ctx.say(said)  # each file shows at the bin's foot as it comes in (incoming.py)
        return jobs

    @registry.panel_action("bin.cancel_incoming", "Cancel a file coming into the bin")
    def cancel_incoming(self, library="", job=0):
        """Stop a file coming into the bin (CancelIngest): its row stays, canceled, until
        it is removed or tried again."""
        try:
            self.ctx.engine.cancel_ingest(of=[(library, int(job))])
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"cancel: {ex}")

    @registry.panel_action("bin.retry_incoming", "Try again a file that didn't come into the bin")
    def retry_incoming(self, library="", job=0):
        """Ingest again a file that failed or was canceled, into this bin (Ingest with
        retry)."""
        try:
            self.ctx.engine.retry_ingest([(library, int(job))])
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("try again: {problem}", problem=ex))

    @registry.panel_action("bin.remove_incoming", "Remove a file that didn't come into the bin")
    def remove_incoming(self, library="", job=0):
        """Take away the row of a file that didn't come in (ClearIngested with its job)."""
        try:
            self.ctx.engine.clear_ingested([(library, int(job))])
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"remove: {ex}")

    def state(self):
        return {"unfolded": sorted(self.unfolded)}

    def restore(self, s):
        self.unfolded = set(s.get("unfolded", []))

    def keep_view(self):
        """Its view kept as it is now, for when it opens again: column widths and the frame
        size not yet kept (they wait for the dragging to stop), and where it is scrolled to."""
        if not self.bin or self.said_gone is not False:
            return
        try:
            if self.keep_timer.isActive():
                self.keep_timer.stop()
                self.keep_columns()
            if self.width_timer.isActive():
                self.width_timer.stop()
                self.keep_frame_width()
            fh, fv = self.frames.horizontalScrollBar().value(), self.frames.verticalScrollBar().value()
            at = {"frames": [fh, fv], "list": self.table.verticalScrollBar().value()}
            if at != self.view.get(SCROLL):
                self.set_view(SCROLL, at)
        except Exception:  # noqa: BLE001  (the project closed first)
            pass

    def scroll_back(self):
        """Scrolled to where it was when it was closed."""
        at = self.view.get(SCROLL) or {}
        try:
            self.frames.update_extent()
            x, y = (at.get("frames") or [0, 0])[:2]
            self.frames.horizontalScrollBar().setValue(int(x))
            self.frames.verticalScrollBar().setValue(int(y))
            self.table.verticalScrollBar().setValue(int(at.get("list") or 0))
        except (RuntimeError, TypeError, ValueError):  # closed again, or a value of another shape
            pass

    def close(self):
        self.keep_view()
        try:
            SH.holds(self.ctx._shell).changed.disconnect(self.holds_changed)
        except (RuntimeError, TypeError):
            pass
        if self.bin:
            SH.let_go(self.ctx, self.bin)  # closing a bin lets go of it


def open_bins(sh):
    """The open bins' panel ids."""
    return [pid for pid, h in sh.widgets.items() if h.panel["kind"] == "bin"]


@A.action("bins.close_all", "Close all bins")
def close_all_bins(ctx):
    """Close every open bin, wherever it is in the layout, and what is loaded from them: a
    monitor showing a clip or sequence of a closed bin is emptied. Each bin's view (a list
    or frames, its columns, its frames' places and size, where it was scrolled to) is kept
    for when it opens again. Gives how many were closed."""
    sh = ctx.shell
    ids = open_bins(sh)
    if not ids:
        sh.say(TX.tr("No bin is open"))
        return 0
    sh.close_bins(ids)
    sh.say(TX.trn("Closed {n} bin", "Closed {n} bins", len(ids)))
    return len(ids)


@A.action("bin.show", "Show clips or sequences in their bins")
def show_in_bins(ctx, ids=()):
    """Choose clips and sequences (`ids`) in their bins, opening a bin that isn't open,
    the first one's bin brought forward: for pointing at things (an AI showing what it
    changed, a script). Gives the ids shown, each with the bin it is in; those in no bin
    are left out."""
    sh = ctx.shell
    ids = [int(i) for i in (ids or ())]
    holders = {}
    for o in ctx.engine.objects(kinds=(BIN,)):
        if (o.get("props") or {}).get(SCENE_OF):
            continue  # a scene's takes, the Page's: not a bin to show
        for i in (o.get("props") or {}).get(CONTENTS) or []:
            holders.setdefault(i, o["id"])
    by_bin = {}
    for i in ids:
        if i in holders:
            by_bin.setdefault(holders[i], []).append(i)
    shown = {}
    first = None
    tree = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "bins" and getattr(h, "instance", None) is not None), None)
    for b, chosen in by_bin.items():
        pid = next((p for p, h in sh.widgets.items() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == b), None)
        if pid is None and tree is not None:
            tree.open_bin(b)
            pid = next((p for p, h in sh.widgets.items() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == b), None)
        if pid is None:
            continue
        sh.widgets[pid].instance.select(chosen)
        first = first or pid
        shown.update({i: b for i in chosen})
    if first is not None:
        sh.show_panel(first)
    return shown
