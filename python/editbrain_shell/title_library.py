"""The Titler's presets as a library to look through (the Titler's Presets tab): a tile for
each, drawn over the picture at the record playhead, not a stock background; a search and
a choice by group (and Mine, presets saved here).

Pointing at a tile plays its animation there, and after a moment the record monitor shows
it over the cut (a preview, taken back when the pointer moves off). Double-click or Enter
cuts it in at the record playhead (titler.from_preset); dragged, it is made and dropped
like a clip from a bin, onto the timeline where it lands. Either is one undo step. The
presets, their documents and the titles made from them are the engine's (GetTitlePresets,
MakeTitle, CutTitleIn).
"""

import json
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from .actions import FLICKS

TILE = (192, 108)
FRAMES = 10  # a hovered tile's animation, in this many pictures
PREVIEW_MS = 450  # pointing this long shows it on the record monitor
OBJECTS_MIME = "application/x-editbrain-objects"
PRESET_MIME = "application/x-editbrain-title-preset"  # the preset a dragged tile was made from: the record monitor cuts it in


def picture_at_record(sh, width):
    """The picture at the record playhead, small: (QImage or None, pending)."""
    e = sh.engine
    rec = sh.monitor_states.get("record")
    if rec is None or not rec.sequence:
        return None, False
    ff = FLICKS * rec.rate[1] // rec.rate[0]
    at = rec.frame * ff
    try:
        tl = e.timeline(rec.sequence, start=at, end=at + ff)
    except Exception:  # noqa: BLE001
        return None, False
    under = []
    for tr in tl.get("tracks") or []:
        if tr.get("kind") not in ("video", "Video"):
            continue
        for it in tr.get("items") or []:
            c = (it.get("source") or {}).get("Clip", {}).get("clip")
            if c and it["start"] <= at < it["start"] + it["dur"]:
                under.append((c, it["source_in"] + at - it["start"]))
    if not under:
        return None, False
    try:
        titled = {o["id"] for o in e.objects(ids=sorted({c for c, _ in under})) if isinstance(o["props"].get("editbrain.titler"), dict)}
    except Exception:  # noqa: BLE001
        titled = set()
    pics = [(c, t) for c, t in under if c not in titled]
    if not pics:
        return None, False
    clip, t = pics[-1]
    try:
        got = e.thumbnails([clip], width=width, at=[t])[0]
    except Exception:  # noqa: BLE001
        return None, False
    if got.get("pending"):
        return None, True
    if got.get("error") or not got.get("rgb"):
        return None, False
    img = QtGui.QImage(got["rgb"], got["width"], got["height"], got["width"] * 3, QtGui.QImage.Format.Format_RGB888).copy()
    return img, False


def checker(w, h):
    img = QtGui.QImage(w, h, QtGui.QImage.Format.Format_RGB32)
    p = QtGui.QPainter(img)
    for y in range(0, h, 12):
        for x in range(0, w, 12):
            p.fillRect(x, y, 12, 12, QtGui.QColor("#4a4a4a" if (x // 12 + y // 12) % 2 else "#3a3a3a"))
    p.end()
    return img


def frames_of(doc):
    """How many frames a preset's title runs, for its animation (at least two seconds)."""
    last = int(doc.get("duration_frames") or 0)
    for l in doc.get("layers") or []:
        for ks in (l.get("keyframes") or {}).values():
            last = max([last] + [int(k.get("t", 0)) for k in ks])
        for a in l.get("animators") or []:
            for ks in (a.get("keyframes") or {}).values():
                last = max([last] + [int(k.get("t", 0)) for k in ks])
    return max(48, last + 12)


class Tiles(QtWidgets.QListWidget):
    """The tiles; dragging one makes the title and drags it like a clip from a bin."""

    def __init__(self, library):
        super().__init__()
        self.library = library
        self.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.setIconSize(QtCore.QSize(*TILE))
        self.setGridSize(QtCore.QSize(TILE[0] + 14, TILE[1] + 34))
        self.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.setMovement(QtWidgets.QListView.Movement.Static)
        self.setWordWrap(True)
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setUniformItemSizes(True)
        self.setSpacing(4)

    def startDrag(self, actions):
        item = self.currentItem()
        if item is None:
            return
        self.library.stop_hover()
        clip = self.library.make(item.data(QtCore.Qt.ItemDataRole.UserRole))
        if not clip:
            return
        md = QtCore.QMimeData()
        md.setData(OBJECTS_MIME, json.dumps([clip]).encode())
        md.setData(PRESET_MIME, json.dumps({"preset": item.data(QtCore.Qt.ItemDataRole.UserRole), "clip": clip}).encode())
        drag = QtGui.QDrag(self)
        drag.setMimeData(md)
        drag.setPixmap(item.icon().pixmap(QtCore.QSize(TILE[0] // 2, TILE[1] // 2)))
        if drag.exec(QtCore.Qt.DropAction.CopyAction) == QtCore.Qt.DropAction.IgnoreAction:
            self.library.unmake(clip)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.library.stop_hover()


class Library(QtWidgets.QWidget):
    """The presets to look through, for the Titler panel `panel`."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.ctx = panel.ctx
        self.sh = panel.ctx._shell
        self.group = ""  # "" every group
        self.ground = None  # the picture at the record playhead the tiles are drawn on
        self.ground_key = None
        self.hovered = None  # (preset name, [QIcon...], index)
        self.previewing = None  # the preset shown on the record monitor (an open preview)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText(TX.tr("Search presets"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        lay.addWidget(self.search)
        self.chips = QtWidgets.QHBoxLayout()
        self.chips.setSpacing(4)
        self.chip_group = QtWidgets.QButtonGroup(self)
        self.chip_group.setExclusive(True)
        lay.addLayout(self.chips)
        self.tiles = Tiles(self)
        self.tiles.itemEntered.connect(self.hover)
        self.cut_at = None  # (preset, when) cut in last
        self.tiles.itemDoubleClicked.connect(lambda it: self.cut_in(it.data(QtCore.Qt.ItemDataRole.UserRole)))
        self.tiles.itemActivated.connect(lambda it: self.cut_in(it.data(QtCore.Qt.ItemDataRole.UserRole)))
        lay.addWidget(self.tiles, 1)
        self.anim = QtCore.QTimer(self, interval=90)
        self.anim.timeout.connect(self.step)
        self.dwell = QtCore.QTimer(self, singleShot=True, interval=PREVIEW_MS)
        self.dwell.timeout.connect(self.start_preview)
        self.retry = QtCore.QTimer(self, singleShot=True, interval=400)
        self.retry.timeout.connect(self.refresh)
        self.presets = []
        self.docs = {}  # each preset's document, its fields at their defaults
        self.icons = {}
        self.make_chips()

    # The tiles.

    def make_chips(self):
        while self.chips.count():
            w = self.chips.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.presets = self.ctx.engine.title_presets()
        self.docs = {}
        groups = []
        for p in self.presets:
            g = "Mine" if p["saved"] else p["group"]  # not text
            p["shown_group"] = g
            if g not in groups:
                groups.append(g)
        for g in [""] + groups:
            b = QtWidgets.QToolButton(text=TX.tr("Mine") if g == "Mine" else g or TX.tr("All"), checkable=True)
            b.setChecked(g == self.group)
            b.clicked.connect(lambda _=False, gg=g: self.choose_group(gg))
            self.chip_group.addButton(b)
            self.chips.addWidget(b)
        self.chips.addStretch(1)

    def choose_group(self, g):
        self.group = g
        self.fill()

    def shown(self):
        q = self.search.text().strip().lower()
        return [p for p in self.presets if (not self.group or p["shown_group"] == self.group)
                and (not q or q in f"{p['title']} {p['about']} {p['group']}".lower())]

    def fill(self):
        self.stop_hover()
        self.tiles.clear()
        for p in self.shown():
            it = QtWidgets.QListWidgetItem(self.icons.get(p["name"]) or QtGui.QIcon(), p["title"])
            it.setData(QtCore.Qt.ItemDataRole.UserRole, p["name"])
            it.setToolTip(p["about"])
            self.tiles.addItem(it)

    def refresh(self):
        """The tiles drawn again over the picture at the record playhead, if it moved."""
        if not self.isVisible():
            return
        rec = self.sh.monitor_states.get("record")
        key = (rec.sequence, rec.frame) if rec is not None else None
        if key == self.ground_key and self.icons:
            return
        img, pending = picture_at_record(self.sh, TILE[0])
        if pending:
            self.retry.start()
        self.ground_key = None if pending else key
        self.ground = img
        self.icons = {p["name"]: self.icon(p["name"], None) for p in self.presets}
        self.fill()

    def doc(self, name):
        """Preset `name`'s document, asked of the engine once."""
        if name not in self.docs:
            self.docs[name] = self.ctx.engine.title_preset(name)
        return self.docs[name]

    def picture(self, name, frame):
        """Preset `name` drawn at `frame` over the ground, as a QImage of TILE."""
        w, h = TILE
        doc = self.doc(name)
        out = (self.ground.scaled(w, h, QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding, QtCore.Qt.TransformationMode.SmoothTransformation).copy(0, 0, w, h)
               if self.ground is not None else checker(w, h)).convertToFormat(QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        if frame is None:
            frame = frames_of(doc) // 2
        try:
            _info, rgba, iw, ih = self.ctx.engine.titler("render", doc, width=w, height=h, frame=frame)
            over = QtGui.QImage(rgba, iw, ih, iw * 4, QtGui.QImage.Format.Format_RGBA8888_Premultiplied).copy()
            p = QtGui.QPainter(out)
            p.drawImage(0, 0, over)
            p.end()
        except Exception:  # noqa: BLE001  (a preset that won't draw: its ground alone)
            pass
        return out

    def icon(self, name, frame):
        return QtGui.QIcon(QtGui.QPixmap.fromImage(self.picture(name, frame)))

    # Pointing at one.

    def hover(self, item):
        name = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if self.hovered and self.hovered[0] == name:
            return
        self.stop_hover()
        n = frames_of(self.doc(name))
        self.hovered = [name, [self.icon(name, round(k * (n - 1) / (FRAMES - 1))) for k in range(FRAMES)], 0, item]
        self.anim.start()
        self.dwell.start()

    def step(self):
        h = self.hovered
        if not h:
            self.anim.stop()
            return
        h[2] = (h[2] + 1) % len(h[1])
        try:
            h[3].setIcon(h[1][h[2]])
        except RuntimeError:  # the item is gone (filled again)
            self.hovered = None

    def stop_hover(self):
        self.anim.stop()
        self.dwell.stop()
        h, self.hovered = self.hovered, None
        if h:
            try:
                h[3].setIcon(self.icons.get(h[0]) or QtGui.QIcon())
            except RuntimeError:
                pass
        self.stop_preview()

    def start_preview(self):
        """The hovered preset over the cut on the record monitor: a preview, taken back
        when the pointer moves off."""
        if not self.hovered or self.previewing:
            return
        sh, e = self.sh, self.ctx.engine
        from . import titler as T
        rec = sh.monitor_states.get("record")
        if rec is None or not rec.sequence or rec.moving:
            return  # nothing to show it over
        name = self.hovered[0]
        doc = self.doc(name)
        try:
            e.begin(TX.tr("Preview a title preset"), preview=True)
            self.previewing = name
            self.panel.previewing = True
            e.add_title(doc["preset"]["title"], {"text": ""}, props={T.PROP: doc}, label=TX.tr("Preview a title preset"), cut_in=True)
        except Exception as ex:  # noqa: BLE001
            self.stop_preview()
            self.ctx.say(f"titler: {ex}")

    def stop_preview(self):
        if not self.previewing:
            return
        self.previewing = None
        try:
            self.ctx.engine.abort()
        except Exception:  # noqa: BLE001
            pass
        self.panel.previewing = False

    # Into the cut.

    def cut_in(self, name):
        """A tile double-clicked, or Enter on it. Where a double-click also activates (most
        desktops), both signals come for the one double-click: the second is let go."""
        self.stop_hover()
        now = time.monotonic()
        if self.cut_at is not None and self.cut_at[0] == name and now - self.cut_at[1] < 0.6:
            return
        self.cut_at = (name, now)
        if name:
            self.panel.from_preset(name)
            self.panel.show_edit()
            # The second signal waits behind the making: counted from when that ended.
            self.cut_at = (name, time.monotonic())

    def make(self, name):
        """For a drag: the preset made as a title clip in the bin used last (not cut in)."""
        from . import titler as T
        try:
            return self.ctx.engine.make_title(preset=name, bin=T.last_bin(self.sh))["clip"]
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"titler: {ex}")
            return 0

    def drop_on_record(self, preset, clip):
        """A tile dropped on the record monitor: the title its drag made taken back and
        made again cut in at the record playhead, so making it and cutting it in are
        one undo step (with nothing in the record monitor it stays in the bin)."""
        self.unmake(clip)
        self.cut_in(preset)

    def unmake(self, clip):
        """A drag let go nowhere: the title it made taken back."""
        e = self.ctx.engine
        try:
            if e.project(header=True)["undo"].startswith("New title"):
                e.undo()
        except Exception:  # noqa: BLE001
            pass

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.stop_hover()
