"""What a Characters search found (characters.py, docs/characters-spec.md): a panel like
any other (it docks, tabs and floats) that lasts only while it is open. Close it and it
is gone, nothing left in the project; Keep as a bin makes it an ordinary bin.

Each row is a whole take, marked round its first match. Click one to load it in the
source monitor with those marks; double-click or Space to play it; a take that matches
in more than one place steps through its matches with Next match and Previous match
(each has its marker once kept). Drag takes out to a bin or the timeline as from a bin.
Right-click ▸ It is a… corrects a shot called wrongly: kept with the project, never
overwritten by a later run."""

import json

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import characters as CH
from editbrain_shell import controls as CT
from editbrain_shell import faces as FC
from editbrain_shell import help as H
from editbrain_shell import menus as M

MIME = "application/x-editbrain-objects"  # as bins drag clips: a JSON list of ids
VIEW_PREF = "found.view"  # list or frames
ROW = QtCore.Qt.ItemDataRole.UserRole
THUMB_W = 160


def clock(secs):
    secs = int(secs)
    return f"{secs // 60}:{secs % 60:02d}"


class Takes(QtWidgets.QTreeWidget):
    """The list: takes dragged out as clips."""

    def mimeData(self, items):
        m = QtCore.QMimeData()
        m.setData(MIME, json.dumps([it.data(0, ROW)["clip"] for it in items if it.data(0, ROW)]).encode())
        return m

    def mimeTypes(self):
        return [MIME]


class Frames(QtWidgets.QListWidget):
    """The frames: the same takes as pictures."""

    def mimeData(self, items):
        m = QtCore.QMimeData()
        m.setData(MIME, json.dumps([it.data(ROW)["clip"] for it in items if it.data(ROW)]).encode())
        return m

    def mimeTypes(self):
        return [MIME]


@registry.panel("found", "Found")
class Found(registry.Panel):
    """A search's takes, while it is open (args: search, its number)."""

    keys = {"space": "found.play", "return": "found.load", "enter": "found.load", "alt+arrowright": "found.next_match", "alt+arrowleft": "found.previous_match"}

    def build(self):
        self.n = int(self.ctx.args.get("search", 0))
        self.got = CH.FOUND.get(self.n) or {"takes": [], "label": "", "read": 0, "unread": 0}
        self.at = {}  # clip -> which of its matches its marks are round
        e = self.ctx.engine
        try:
            self.view = e.preferences(VIEW_PREF).get(VIEW_PREF) or "list"
        except Exception:  # noqa: BLE001
            self.view = "list"
        th = self.ctx.theme
        sp = int(th.size("space_3"))
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(sp, sp, sp, sp)
        lay.setSpacing(sp)
        self.banner = CT.Banner(self.ctx, "", TX.tr("These takes are here only while this panel is open. Keep as a bin makes a bin of them."), "info", closable=True)
        lay.addWidget(self.banner)
        self.views = QtWidgets.QStackedWidget()
        self.list = Takes()
        self.list.setHeaderLabels([TX.tr("Take"), TX.tr("Shot"), TX.tr("Who"), "In", TX.tr("Length"), TX.tr("Matches")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setAlternatingRowColors(True)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setDragEnabled(True)
        self.list.setMinimumWidth(1)
        self.list.itemClicked.connect(lambda it, _c: self.load_take(it.data(0, ROW)))
        self.list.itemDoubleClicked.connect(lambda it, _c: self.load_take(it.data(0, ROW), play=True))
        self.list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(lambda pos: self.menu(self.list.viewport().mapToGlobal(pos)))
        H.tag(self.list, "panel/found")
        self.views.addWidget(self.list)
        self.frames = Frames()
        self.frames.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.frames.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.frames.setMovement(QtWidgets.QListView.Movement.Static)
        self.frames.setIconSize(QtCore.QSize(THUMB_W, THUMB_W * 9 // 16))
        self.frames.setSpacing(int(th.size("space_2")))
        self.frames.setWordWrap(True)
        self.frames.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.frames.setDragEnabled(True)
        self.frames.setMinimumWidth(1)
        self.frames.itemClicked.connect(lambda it: self.load_take(it.data(ROW)))
        self.frames.itemDoubleClicked.connect(lambda it: self.load_take(it.data(ROW), play=True))
        self.frames.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.frames.customContextMenuRequested.connect(lambda pos: self.menu(self.frames.viewport().mapToGlobal(pos)))
        H.tag(self.frames, "panel/found")
        self.views.addWidget(self.frames)
        lay.addWidget(self.views, 1)
        foot = QtWidgets.QHBoxLayout()
        self.count = CT.dim(QtWidgets.QLabel(""))
        self.count.setMinimumWidth(1)
        foot.addWidget(self.count, 1)
        self.lay_button = CT.Button(self.ctx, TX.tr("Lay out in a sequence"), command="found.lay_out", key=False)
        foot.addWidget(self.lay_button)
        self.keep_button = CT.Button(self.ctx, TX.tr("Keep as a bin"), kind="primary", command="found.keep", key=False)
        foot.addWidget(self.keep_button)
        lay.addLayout(foot)
        self.pictures = QtCore.QTimer(singleShot=True, interval=400)
        self.pictures.timeout.connect(self.fill_pictures)
        self.fill()
        self.set_view(self.view)
        return root

    def header(self):
        self.view_seg = CT.Segmented(self.ctx, [("list", TX.tr("List")), ("frames", TX.tr("Frames"))], self.view, self.set_view)
        return self.view_seg

    def set_view(self, v):
        self.view = v if v in ("list", "frames") else "list"
        self.views.setCurrentWidget(self.frames if self.view == "frames" else self.list)
        try:
            self.ctx.engine.set_preference(VIEW_PREF, self.view)
        except Exception:  # noqa: BLE001
            pass
        if self.view == "frames":
            self.fill_pictures()

    def names(self):
        try:
            return FC.names(self.ctx.engine)
        except Exception:  # noqa: BLE001
            return {}

    def fill(self):
        names = self.names()
        self.list.clear()
        self.frames.clear()
        for t in self.got["takes"]:
            m = t["matches"][self.at.get(t["clip"], 0) % len(t["matches"])]
            shot = " · ".join(x for x in (TX.tr(CH.SHOT_NAMES[m["size"]]) if m["size"] else "", TX.tr(CH.SHOT_NAMES[m["count"]]) if m["count"] != "single" or not m["size"] else "") if x)
            who = ", ".join(names.get(p, f"Person {p}") for p in m["people"])
            more = len(t["matches"])
            notes = (TX.tr("{count} matches", count=more) if more > 1 else "") + ("  " + (TX.tr("reframes, likely a camera move") if t.get("move") else TX.tr("reframes")) if t.get("reframes") else "")
            it = QtWidgets.QTreeWidgetItem([t["name"], shot, who, clock(m["t0"]), TX.tr("{seconds} s", seconds=max(1, int(round(m['t1'] - m['t0'])))), notes.strip()])
            it.setData(0, ROW, t)
            it.setToolTip(0, "\n".join(x["label"] for x in t["matches"]))
            self.list.addTopLevelItem(it)
            fr = QtWidgets.QListWidgetItem(f"{t['name']}\n{shot}" + (f" · {who}" if who else ""))
            fr.setData(ROW, t)
            fr.setToolTip(it.toolTip(0))
            fr.setSizeHint(QtCore.QSize(THUMB_W + 12, THUMB_W * 9 // 16 + 44))
            self.frames.addItem(fr)
        for c in range(self.list.columnCount()):
            self.list.resizeColumnToContents(c)
        n = len(self.got["takes"])
        unread = self.got.get("unread") or 0
        self.count.setText(TX.trn("{n:,} take", "{n:,} takes", n) + (" · " + TX.tr("{count} not yet read for faces", count=f"{unread:,}") if unread else ""))
        self.keep_button.setEnabled(bool(n))
        self.lay_button.setEnabled(bool(n))
        self.have = set()

    def fill_pictures(self):
        """Each take's frame at its match's in, as they are made."""
        if getattr(self, "closed", False) or self.view != "frames":
            return
        want = [(i, self.frames.item(i).data(ROW)) for i in range(self.frames.count()) if i not in self.have][:48]
        if not want:
            return
        try:
            got = self.ctx.engine.thumbnails([t["clip"] for _, t in want], THUMB_W, [t["in"] for _, t in want])
        except Exception:  # noqa: BLE001
            return
        pending = False
        for (i, _t), th in zip(want, got):
            if th.get("pending"):
                pending = True
                continue
            self.have.add(i)
            if th.get("error") or not th.get("rgb"):
                continue
            img = QtGui.QImage(th["rgb"], th["width"], th["height"], th["width"] * 3, QtGui.QImage.Format.Format_RGB888).copy()
            self.frames.item(i).setIcon(QtGui.QIcon(QtGui.QPixmap.fromImage(img)))
        if pending or len(self.have) < self.frames.count():
            self.pictures.start()

    def chosen(self):
        """The takes chosen, in the view showing."""
        if self.view == "frames":
            return [it.data(ROW) for it in self.frames.selectedItems()]
        return [it.data(0, ROW) for it in self.list.selectedItems()]

    def current(self):
        """The take the view showing is on; else the one the other view is on (chosen
        there before the view was changed)."""
        fr, li = self.frames.currentItem(), self.list.currentItem()
        first, second = (fr, li) if self.view == "frames" else (li, fr)
        it = first if first is not None else second
        if it is None:
            return None
        return it.data(ROW) if it is fr else it.data(0, ROW)

    def load_take(self, t, play=False, k=None):
        """A take in the source monitor, marked round a match of it, parked at the in."""
        if not t:
            return False
        e = self.ctx.engine
        if k is not None:
            self.at[t["clip"]] = k % len(t["matches"])
        try:
            e.set_monitor("source")
            e.play_clip(t["clip"])
            i, _o = CH.mark(e, t, self.at.get(t["clip"], 0))
            r = (e.clips([t["clip"]])[0].get("rate")) or [24, 1]
            e.seek_frame(i * r[0] // (CH.F * r[1]))
            if play:
                e.play()
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"Couldn't load {t['name']}: {ex}")
            return False
        return True

    @registry.panel_action("found.load", "Load the found take, marked round its match")
    def load(self):
        """The take chosen in the results loaded into the source monitor, its in and out
        round the match, parked at the in."""
        t = self.current()
        if t is None:
            self.ctx.tip(TX.tr("Choose a take in the list first"), self.views)
            return False
        return self.load_take(t)

    @registry.panel_action("found.play", "Play the found take from its match")
    def play(self):
        """The take chosen in the results played in the source monitor from its match's in."""
        t = self.current()
        if t is None:
            self.ctx.tip(TX.tr("Choose a take in the list first"), self.views)
            return False
        return self.load_take(t, play=True)

    def step(self, by):
        t = self.current()
        if t is None:
            self.ctx.tip(TX.tr("Choose a take in the list first"), self.views)
            return False
        if len(t["matches"]) < 2:
            self.ctx.tip(TX.tr("{name} matches in one place only", name=t['name']), self.views)
            return False
        ok = self.load_take(t, k=self.at.get(t["clip"], 0) + by)
        keep = t["clip"]
        self.fill()
        self.choose(keep)
        if self.view == "frames":
            self.fill_pictures()
        return ok

    def choose(self, clip):
        for i in range(self.list.topLevelItemCount()):
            if self.list.topLevelItem(i).data(0, ROW)["clip"] == clip:
                self.list.setCurrentItem(self.list.topLevelItem(i))
                self.frames.setCurrentRow(i)

    @registry.panel_action("found.next_match", "Go to the found take's next match")
    def next_match(self):
        """The chosen take's marks moved round its next match (a take that matches in more
        than one place), loaded there; after the last, the first again."""
        return self.step(1)

    @registry.panel_action("found.previous_match", "Go to the found take's match before")
    def previous_match(self):
        """The chosen take's marks moved round the match before, loaded there."""
        return self.step(-1)

    @registry.panel_action("found.keep", "Keep the found takes as a bin")
    def keep(self, name=None):
        """The results made an ordinary bin: each whole take, marked round its first
        match, a marker at every match. One undo step; this panel closes and the bin
        opens. Gives the bin's id."""
        if not self.got["takes"]:
            return None
        try:
            bin_ = CH.keep_as_bin(self.ctx.engine, self.got, name)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Keep as a bin: {problem}", problem=ex))
            return None
        sh, mine = self.ctx._shell, self.ctx.panel["id"]
        label = (name or self.got["label"]).strip() or TX.tr("Found")
        sh.open_panel({"id": f"bin-{bin_}", "kind": "bin", "title": label, "args": {"bin": bin_}}, next_to=mine)
        self.ctx.say(TX.tr("{label} kept as a bin", label=label))
        QtCore.QTimer.singleShot(0, lambda: sh.close_in_place([mine]))
        return bin_

    @registry.panel_action("found.lay_out", "Lay the found takes out in a new sequence")
    def lay_out(self):
        """The results cut end to end, each from its in to its out, into a new sequence in
        the bin used last, to look through (the engine's LayOutShots, one undo step),
        loaded into the record monitor. Gives the sequence's id."""
        from editbrain_shell import actions as A
        e, sh = self.ctx.engine, self.ctx._shell
        # Each take by the match it is on.
        takes = [{**t, "matches": [t["matches"][self.at.get(t["clip"], 0) % len(t["matches"])]]} for t in self.chosen() or self.got["takes"]]
        host = sh.widgets.get(sh.last_focused.get("bin")) or next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)
        try:
            if host is None or host.instance is None:
                raise RuntimeError(TX.tr("open a bin to make the sequence in"))
            made = A.asked(A.Context(sh, self.ctx.panel), lambda **choices: e.lay_out_shots(takes, self.got["label"], bin=host.instance.bin, **choices))
            if made is None:
                return None
            num, den = made["rate"]
            e.set_monitor("record")
            e.play_sequence(made["sequence"])
            e.seek_frame(made["end"] * num // (705_600_000 * den))
            sh.say(f"{made['name']}: {made['format']}, in {host.panel['title']}")
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Lay out in a sequence: {problem}", problem=ex))
            return None
        return made["sequence"]

    def fix(self, t, shot):
        m = t["matches"][self.at.get(t["clip"], 0) % len(t["matches"])]
        CH.fix(self.ctx.engine, t["media"], m["t0"], m["t1"], shot)
        now = CH.stretch(self.ctx.engine, t["media"], m["t0"], m["t1"])  # as the engine has it, with what was just said
        if now is not None:
            m.update({k: now[k] for k in ("size", "count", "people", "label")})
        keep = t["clip"]
        self.fill()
        self.choose(keep)
        self.ctx.say(TX.tr("{name} at {when} is a {shot}: kept", name=t['name'], when=clock(m['t0']), shot=TX.tr(CH.SHOT_NAMES[shot]).lower()))

    def more_menu(self, at):
        self.menu(at)
        return True

    def menu(self, at):
        t = self.current()
        m = M.Menu(self.ctx, "found.take", t["name"] if t else TX.tr("Found"), help="panel/found", parent=self.views, own=True)
        none = None if t else TX.tr("choose a take first")
        m.command("found.load", why=none)
        m.command("found.play", why=none)
        one = none or (None if len(t["matches"]) > 1 else TX.tr("it matches in one place only"))
        m.command("found.next_match", why=one)
        m.command("found.previous_match", why=one)
        m.sep()
        is_a = m.sub(TX.tr("It is a…"))
        if t:
            cur = t["matches"][self.at.get(t["clip"], 0) % len(t["matches"])]
            for k in CH.LIST + ["single"]:
                is_a.do(TX.tr(CH.SHOT_NAMES[k]), lambda k=k: self.fix(t, k), checked=k in (cur["size"], cur["count"]))
        else:
            is_a.none()
        m.sep()
        m.command("found.lay_out")
        m.command("found.keep")
        m.exec(at)

    def on_event(self, event):
        pass

    def close(self):
        self.closed = True
        CH.forget(self.n)
