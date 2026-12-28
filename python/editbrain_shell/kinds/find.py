"""Find: one search over the footage (docs/help/panels/find.md): words said, bins, people
and shots, and markers and notes, grouped by kind, each result a stretch of a clip. A
click loads it into the source monitor marked round what was found; a double-click plays
it. Modern's rail has it under Bins (docs/second-shells.md); Window ▸ Other panels
opens it in any face. The search itself is Flow's (shells/flow/find.py), asked on a thread of
its own so a big project's never holds the shell."""

import threading

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as C
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell.shells.flow import find as FF

ROW = QtCore.Qt.ItemDataRole.UserRole
TYPED_MS = 350  # how long after the last letter a search is made


class Told(QtCore.QObject):
    found = QtCore.Signal(int, object)  # which asking, and its groups (or what went wrong)


@registry.panel("find", "Find")
class Find(registry.Panel):
    """Search the footage by what is said, a bin's clip names, who is in the shot and how
    big, and markers and notes."""

    def build(self):
        t = self.ctx.theme
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        m = int(t.size("space_3"))
        v.setContentsMargins(m, m, m, m)
        v.setSpacing(int(t.size("space_2")))
        self.field = QtWidgets.QLineEdit()
        self.field.setObjectName("find_field")
        self.field.setPlaceholderText(TX.tr("Words said, a clip's name, who is in the shot, a marker"))
        self.field.setClearButtonEnabled(True)
        self.field.setProperty("editbrain_takes_keys", True)
        H.tag(self.field, "panel/find")
        v.addWidget(self.field)
        self.said = C.dim(QtWidgets.QLabel(TX.tr("Type what to look for.")))
        self.said.setWordWrap(True)
        self.said.setMinimumWidth(1)
        v.addWidget(self.said)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderHidden(True)
        self.list.setRootIsDecorated(False)
        self.list.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(lambda p: self.row_menu(self.list.viewport().mapToGlobal(p), self.list.itemAt(p)))
        v.addWidget(self.list, 1)
        self.asked, self.groups = 0, []
        self.told = Told()
        self.told.found.connect(self.show_found)
        self.typed = QtCore.QTimer(singleShot=True, interval=TYPED_MS)
        self.typed.timeout.connect(self.search)
        self.field.textChanged.connect(lambda _t: self.typed.start())
        self.field.returnPressed.connect(self.search)
        self.list.itemClicked.connect(lambda it, _c: self.load(it))
        self.list.itemDoubleClicked.connect(lambda it, _c: self.load(it, play=True))
        return w

    def focus(self):
        self.field.setFocus()
        self.field.selectAll()

    @registry.panel_action("find.search", "Find footage")
    def search(self, text=None):
        """Search for what is typed in the Find panel (`text`, from a script): the words
        said, clips by name, people and shots ("Mara close", "wide", "two-shot"), and
        markers and notes, each result a stretch of a clip. Click one to load it into the
        source monitor marked round it; double-click to play it."""
        if text is not None:
            self.field.blockSignals(True)
            self.field.setText(text)
            self.field.blockSignals(False)
        self.typed.stop()
        text = self.field.text().strip()
        self.asked += 1
        if not text:
            self.groups = []
            self.list.clear()
            self.said.setText(TX.tr("Type what to look for."))
            return
        mine, path = self.asked, self.ctx.engine.path
        seq = self.ctx.monitors["record"].sequence or 0
        self.said.setText(TX.tr("Looking for “{text_}”…", text_=text))

        def work():
            from editbrain.client import Engine
            try:
                got = FF.search(Engine(path), text, seq)
            except Exception as ex:  # noqa: BLE001
                got = ex
            try:
                self.told.found.emit(mine, got)
            except RuntimeError:  # the panel closed while it looked: nobody to tell
                pass
        threading.Thread(target=work, daemon=True, name="find").start()

    def show_found(self, mine, got):
        if mine != self.asked:
            return  # asked again since
        self.list.clear()
        if isinstance(got, Exception):
            self.groups = []
            self.said.setText(f"Couldn't look: {got}")
            return
        self.groups = got
        n = sum(len(rows) for _, rows in got)
        self.said.setText(f"{n} found" if n else TX.tr("Nothing found."))
        for title, rows in got:
            g = QtWidgets.QTreeWidgetItem([f"{title} · {len(rows)}"])
            g.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            g.setFont(0, self.ctx.font("label"))
            self.list.addTopLevelItem(g)
            for r in rows:
                it = QtWidgets.QTreeWidgetItem([r["label"]])
                it.setData(0, ROW, r)
                it.setToolTip(0, r["label"])
                g.addChild(it)
            g.setExpanded(True)

    def chosen(self):
        it = self.list.currentItem()
        return it if it is not None and it.data(0, ROW) else None

    @registry.panel_action("find.load", "Load what was found in the source monitor")
    def load_chosen(self):
        """The chosen result's clip into the source monitor, marked round what was found
        (a click on a result does this)."""
        self.load(self.chosen())

    @registry.panel_action("find.play", "Play what was found")
    def play_chosen(self):
        """The chosen result's clip into the source monitor, marked round what was found,
        and played from there (a double-click on a result does this)."""
        self.load(self.chosen(), play=True)

    def load(self, item, play=False):
        """The result's clip into the source monitor, marked round what was found."""
        r = item.data(0, ROW) if item is not None else None
        if not r:
            return
        e = self.ctx.engine
        try:
            e.set_monitor("source")
            e.play_clip(r["clip"], start_at=r.get("in") or 0)
            if r.get("dur"):
                e.set_marks(r["clip"], r.get("in") or 0, (r.get("in") or 0) + r["dur"])
            if play:
                e.play()
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Find: {problem}", problem=ex))

    def row_menu(self, at, item):
        r = item.data(0, ROW) if item is not None else None
        if not r:
            return self.ctx.panel_menu(at)
        self.list.setCurrentItem(item)
        m = M.Menu(self.ctx, "find.row", r["label"][:60], help="panel/find", parent=self.list, own=True)
        m.command("find.load", TX.tr("Load in the source monitor"))
        m.command("find.play", TX.tr("Play it"))
        m.exec(at)

    def more_menu(self, at):
        m = M.Menu(self.ctx, "find", TX.tr("Find"), help="panel/find", parent=self.list)
        m.command("find.search", TX.tr("Find again"))
        m.exec(at)
        return True
