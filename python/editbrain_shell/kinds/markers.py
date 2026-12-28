"""The Markers panel: the markers of what the active monitor shows, by time, where their
names and notes are typed. With the record monitor active: its sequence's own markers
and its clips' (each use of a clip marker a row); with the source monitor active: its
clip's. A line at the top says which.

Color, timecode, where it is, name, note and clip. Show picks all, the sequence's or
the clips'; Find narrows to rows whose name, note or clip hold the words. Click a row to
go there on that monitor; Enter, F2 or a double-click on the name or note types in it
(Enter keeps it, Esc does not); a click on the color picks another; Delete removes it.
Ctrl+F5 opens it on the new marker's note, ready to type."""

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import buttons as B
from editbrain_shell import help as H
from editbrain_shell import markers as MR
from editbrain_shell import menus as M
from editbrain_shell.overflow import FlowLayout

COLUMNS = ["", TX.tr_later("Timecode"), TX.tr_later("On"), TX.tr_later("Name"), TX.tr_later("Note"), TX.tr_later("Clip")]
COLOUR, NAME, NOTE = 0, 3, 4
TYPED = {NAME: "name", NOTE: "note"}  # the columns typed in, and what each sets
SHOW = [("all", TX.tr_later("All")), ("sequence", TX.tr_later("Sequence")), ("clips", TX.tr_later("Clips"))]
ROLE = {"record": 1, "source": 2}


@registry.panel("markers", "Markers")
class Markers(registry.Panel):

    keys = {"delete": "markers.remove", "backspace": "markers.remove", "enter": "markers.edit", "return": "markers.edit", "f2": "markers.edit"}

    def build(self):
        self.role, self.shown = None, None  # the monitor followed, and (sequence, clip) it shows
        self.rows, self.all = [], []  # GetMarkers' rows: as shown, and every one
        self.filling = False
        self.read_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.read_timer.timeout.connect(self.read)
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)
        self.what = QtWidgets.QLabel()
        lay.addWidget(self.what)
        top = FlowLayout()  # wraps when the panel is narrow
        top.addWidget(QtWidgets.QLabel(TX.tr("Show")))
        self.show = QtWidgets.QComboBox()
        for key, text in SHOW:
            self.show.addItem(TX.tr(text), key)
        self.show.setCurrentIndex(max(0, self.show.findData(self.ctx.args.get("show", "all"))))
        self.show.currentIndexChanged.connect(self.show_changed)
        top.addWidget(self.show)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText(TX.tr("Find in names, notes and clips"))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self.fill)
        top.addWidget(self.find, 1)
        # Add, Edit…, Remove on the bar (docs/design-guide.md: keys or right-click before).
        for text, fn, name in ((TX.tr("Add"), lambda: self.ctx.run("marker.add"), "marker.add"), (TX.tr("Edit…"), self.edit_dialog, "markers.edit"),
                               (TX.tr("Remove"), lambda: self.ctx.run("markers.remove"), "markers.remove")):
            b = H.tag(QtWidgets.QPushButton(text), name)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(fn)
            top.addWidget(b)
        lay.addLayout(top)
        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([TX.tr(c) if c else "" for c in COLUMNS])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(COLOUR, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(COLOUR, 24)
        self.table.setColumnWidth(NOTE, 260)
        self.table.cellClicked.connect(self.clicked)
        self.table.itemChanged.connect(self.typed)
        self.table.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        lay.addWidget(self.table, 1)
        self.empty = QtWidgets.QLabel()
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        H.tag(root, "panel/markers")
        self.read()
        return root

    def show_changed(self):
        self.ctx.set_args(show=self.show.currentData())
        self.fill()

    def on_event(self, event):
        if event.HasField("project"):
            self.read_timer.start()
        elif event.HasField("status"):
            active = next(({1: "record", 2: "source"}.get(m.monitor) for m in event.status.monitors if m.active), None)
            if active and active != self.role:
                self.role = active
                self.read_timer.start()
        elif event.HasField("transport") and event.transport.monitor == ROLE.get(self.role):
            st = self.ctx.monitors[self.role]
            if self.showing(st) != self.shown:
                self.read_timer.start()

    @staticmethod
    def showing(st):
        return (st.sequence, 0) if st.sequence else (0, st.target)

    def read(self):
        """Read the markers of what the active monitor shows again."""
        if self.table.state() == QtWidgets.QAbstractItemView.State.EditingState:
            return  # being typed in: read once it is kept (the change it makes comes back)
        if self.role is None:
            self.role = B.STATES.active if B.STATES.active in ROLE else "record"
        st = self.ctx.monitors[self.role]
        self.shown = self.showing(st)
        seq, clip = self.shown
        self.all = MR.fetch(self.ctx.engine, sequence=seq, clip=clip)["markers"]
        self.tracks, self.clips = {}, {}
        title = ""
        try:
            if seq:
                self.tracks = {t["id"]: t["label"] for t in self.ctx.engine.timeline(seq, end=-1)["tracks"]}
            ids = sorted({r["clip"] for r in self.all if r.get("clip")} | {seq or clip} - {0})
            names = {o["id"]: o["props"].get("editbrain.name", f"clip {o['id']}") for o in self.ctx.engine.objects(ids=ids)} if ids else {}
            self.clips, title = names, names.get(seq or clip, "")
        except Exception:  # noqa: BLE001
            pass
        if self.role == "source":
            self.what.setText(TX.tr("<b>Source:</b> {title}", title=title) if title else TX.tr("<b>Source:</b> nothing loaded"))
        else:
            self.what.setText(TX.tr("<b>Record:</b> {title}", title=title) if title else TX.tr("<b>Record:</b> nothing loaded"))
        self.fill()

    def fill(self):
        show, words = self.show.currentData(), self.find.text().lower().split()
        rows = []
        for r in self.all:
            if show == "sequence" and r["kind"] != "sequence" or show == "clips" and r["kind"] == "sequence":
                continue
            text = " ".join((r.get("name", ""), r.get("note", ""), self.clips.get(r.get("clip"), ""))).lower()
            if all(w in text for w in words):
                rows.append(r)
        chosen, current = {self.key(r) for r in self.chosen_all()}, self.chosen()
        self.rows = rows
        st = self.ctx.monitors[self.role]
        f = st.frame_flicks()
        F = QtCore.Qt.ItemFlag
        self.filling = True
        try:
            self.table.setRowCount(len(rows))
            for n, r in enumerate(rows):
                on = TX.tr("Sequence") if r["kind"] == "sequence" else self.tracks.get(r.get("track"), "") if self.shown[0] else TX.tr("Clip")
                cells = ["", st.timecode(r["at"] // f), on, r.get("name", ""), r.get("note", ""), self.clips.get(r.get("clip"), "")]
                for c, text in enumerate(cells):
                    it = QtWidgets.QTableWidgetItem(text)
                    it.setFlags(F.ItemIsEnabled | F.ItemIsSelectable | (F.ItemIsEditable if c in TYPED else F.NoItemFlags))
                    if c == COLOUR:
                        it.setIcon(MR.swatch(r["colour"]))
                        named = MR.NAMES.get(r['colour'], r['colour'])
                        it.setToolTip(TX.tr("{color}: click for another", color=TX.tr(named)))
                    elif c == NOTE and r.get("note"):
                        it.setToolTip(r["note"])
                    self.table.setItem(n, c, it)
            self.table.clearSelection()
            S = QtCore.QItemSelectionModel.SelectionFlag
            sel, model = self.table.selectionModel(), self.table.model()
            for n, r in enumerate(rows):
                if self.key(r) in chosen:
                    sel.select(model.index(n, 0), S.Select | S.Rows)
                    if current is not None and self.key(r) == self.key(current):
                        sel.setCurrentIndex(model.index(n, 0), S.NoUpdate)
        finally:
            self.filling = False
        self.empty.setVisible(not rows)
        self.empty.setText((TX.tr("Nothing in the source monitor.") if self.role == "source" else TX.tr("Nothing in the record monitor.")) if not any(self.shown) else
                           TX.tr("No markers yet: F5 adds one at the playhead.") if not self.all else TX.tr("None match."))

    @staticmethod
    def key(r):
        return (r["id"], r.get("item"))

    def chosen(self):
        """The row the keys are on: the one typed in, edited or gone to."""
        n = self.table.currentRow()
        return self.rows[n] if 0 <= n < len(self.rows) else None

    def chosen_all(self):
        """Every chosen row, in the list's order."""
        rows = getattr(self, "rows", [])
        return [rows[n] for n in sorted({i.row() for i in self.table.selectedIndexes()}) if n < len(rows)]

    def row_of(self, mid):
        return next((n for n, r in enumerate(self.rows) if r["id"] == mid), None)

    def go(self, n):
        """The monitor the list follows to the row's marker."""
        r = self.rows[n]
        e = self.ctx.engine
        try:
            e.set_monitor(self.role)
            e.seek_frame(r["at"] // self.ctx.monitors[self.role].frame_flicks())
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))

    def clicked(self, n, c):
        if c == COLOUR:
            m = M.Menu(self.ctx, "markers.row", TX.tr("Color"), help="panel/markers", thing=self.rows[n], parent=self.table)
            for key in MR.COLOURS:
                m.do(TX.tr(MR.NAMES[key]), lambda k=key, mid=self.rows[n]["id"]: self.ctx.engine.set_marker(mid, colour=k, label=TX.tr("Marker color")),
                     icon=MR.swatch(key), checked=key == self.rows[n].get("colour"))
            m.exec(self.table.viewport().mapToGlobal(self.table.visualRect(self.table.model().index(n, c)).bottomLeft()))
            return
        self.go(n)

    def typed(self, it):
        """A name or note typed and kept: set on the marker, one undo step."""
        if self.filling or it.column() not in TYPED:
            return
        r = self.rows[it.row()]
        key = TYPED[it.column()]
        text = it.text().strip()
        if text == (r.get(key) or ""):
            return
        try:
            self.ctx.engine.set_marker(r["id"], **{key: text}, label=TX.tr("Marker {what}", what=key))
            r[key] = text
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))
            self.read_timer.start()

    def type_in(self, mid, column=NOTE):
        """Type in a marker's name or note: the row chosen, its cell open."""
        self.read()
        n = self.row_of(mid)
        if n is None:
            return False
        self.table.setFocus()
        self.table.setCurrentCell(n, column)
        self.table.editItem(self.table.item(n, column))
        return True

    def edit_dialog(self):
        """Edit… on the bar: the chosen marker's dialog (name, note, color)."""
        r = self.chosen()
        if r is None:
            self.ctx.tip(TX.tr("choose a marker first"), self.table)
            return
        MR.edit(self.ctx.engine, self.table, r)

    def more_menu(self, at):
        """⋯: the chosen marker's menu (the first, if none is chosen)."""
        if not self.rows:
            return False
        r = self.table.currentRow()
        y = self.table.rowViewportPosition(max(0, r)) + 2
        self.menu(QtCore.QPoint(4, y), at=at)
        return True

    def menu(self, pos, at=None):
        n = self.table.rowAt(pos.y())
        if n < 0:
            return self.ctx.panel_menu(at or self.table.viewport().mapToGlobal(pos))  # below the last marker
        if n not in {i.row() for i in self.table.selectedIndexes()}:
            self.table.selectRow(n)  # a click outside what is chosen chooses its row alone
        r = self.rows[n]
        several = len({x["id"] for x in self.chosen_all()})
        m = M.Menu(self.ctx, "markers.row", r.get("name") or TX.tr("Marker"), help="panel/markers", thing=r, parent=self.table)
        m.command("markers.edit", TX.tr("Type its name"))
        m.do(TX.tr("Edit marker…"), lambda: MR.edit(self.ctx.engine, self.table, r))
        MR.colour_menu(m, self.ctx.engine, r["id"], r.get("colour"))
        m.do(TX.tr("Go to it"), lambda: self.go(n))
        m.sep()
        m.command("marker.next")
        m.command("marker.previous")
        m.command("marker.add")
        m.sep()
        m.command("markers.remove", TX.tr("Remove {n} markers", n=several) if several > 1 else TX.tr("Remove marker"))
        m.exec(at or self.table.viewport().mapToGlobal(pos))

    @registry.panel_action("markers.edit", "Type the name of the marker chosen in the Markers panel")
    def edit_chosen(self):
        """Type in the chosen marker's name, in its row (on the Note column: its note);
        Enter keeps it, Esc does not."""
        r = self.chosen()
        if r is None:
            raise RuntimeError(TX.tr("choose a marker in the list"))
        self.type_in(r["id"], NOTE if self.table.currentColumn() == NOTE else NAME)

    @registry.panel_action("markers.remove", "Remove the markers chosen in the Markers panel")
    def remove_chosen(self):
        """Remove the chosen markers: a clip marker from its clip (and every use of it), a
        sequence marker from the sequence. One undo step for them all."""
        ids = list(dict.fromkeys(r["id"] for r in self.chosen_all()))
        if not ids:
            raise RuntimeError(TX.tr("choose a marker in the list"))
        first = min(i.row() for i in self.table.selectedIndexes())
        self.ctx.engine.remove_annotation(ids if len(ids) > 1 else ids[0], label=TX.tr("Remove {n} markers", n=len(ids)) if len(ids) > 1 else TX.tr("Remove marker"))
        # Gone from the list at once, the row that takes their place chosen: Delete held
        # down removes the next, never one already removed.
        gone = set(ids)
        self.all = [r for r in self.all if r["id"] not in gone]
        self.fill()
        if self.rows:
            self.table.selectRow(min(first, len(self.rows) - 1))
