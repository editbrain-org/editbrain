"""The Edit list panel: lines gathered by their words (editlist.py), one row each, in the
order the new sequence will have them; under the list, the chosen row's words.

Add to edit list (the Transcript panel's button, or here) puts the words chosen there
at the end; Make sequence puts every row end to end in a new sequence. Drag rows to
reorder them; Delete removes the chosen rows, Ctrl+X cuts them and Ctrl+V pastes them
after the row chosen. Choose words of a row below and Delete (or Ctrl+X) cuts them out
of it: at its start or end that trims it, in its middle it splits in two round them.
Enter or a double-click loads a row into the source monitor, marked in and out; a
double-click on a word goes to it there. A click on a row's words searches for them in
the Transcript panel: load another take, click the line, see where it says it. Right-click a row for the tracks it brings
(all its source has, unless chosen). The list is the engine's (editlist.py): kept with
the project, with its own undo (Ctrl+Z, Ctrl+Shift+Z).

Where the transcriber found who speaks, the Speakers column names who says each row's
words, and the speaker list at the top shows only the rows one speaker says (others
hidden, not removed: Make sequence still takes every row)."""

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import transcripts as TS
from editbrain_shell import controls as CT
from editbrain_shell import editlist as EL
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import words as W
from editbrain_shell.wordview import Words

COLUMNS = ["#", TX.tr_later("From"), TX.tr_later("In"), TX.tr_later("Out"), TX.tr_later("Length"), TX.tr_later("Tracks"), TX.tr_later("Speakers"), TX.tr_later("Words")]
ID = QtCore.Qt.ItemDataRole.UserRole


class Rows(QtWidgets.QTreeWidget):
    """The rows, dragged to reorder: the new order kept once dropped."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setHeaderLabels([TX.tr(c) for c in COLUMNS])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)

    def dropEvent(self, e):
        super().dropEvent(e)
        self.panel.reordered()


@registry.panel("editlist", "Edit list")
class EditList(registry.Panel):

    keys = {"delete": "editlist.remove", "backspace": "editlist.remove", "ctrl+x": "editlist.cut", "ctrl+v": "editlist.paste",
            "ctrl+z": "editlist.undo", "ctrl+shift+z": "editlist.redo", "ctrl+r": "editlist.redo",
            "enter": "editlist.load", "return": "editlist.load"}

    def build(self):
        self.list = []  # the rows as kept
        self.names = {}  # source id: its name
        self.filling = False
        # The words view's owner: the chosen row's words.
        self.rows, self.trs, self.chosen, self.anchor, self.cursor, self.playing = [], {}, set(), None, None, None
        self.empty_text = ""
        self.row_shown = None
        self.read_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.read_timer.timeout.connect(self.read)
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)
        top = QtWidgets.QHBoxLayout()
        self.what = QtWidgets.QLabel()
        top.addWidget(self.what, 1)
        # One speaker's rows only.
        self.only_speaker = None
        self.speaker_box = H.tag(QtWidgets.QComboBox(), "editlist.only_speaker")
        self.speaker_box.setToolTip(TX.tr("Show only the rows one speaker says"))
        self.speaker_box.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.speaker_box.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.speaker_box.setVisible(False)
        self.speaker_box.activated.connect(lambda _: self.ctx.run("editlist.only_speaker", name=self.speaker_box.currentData() or ""))
        top.addWidget(self.speaker_box)
        for text, name in ((TX.tr("Add"), "editlist.add"), (TX.tr("Make sequence…"), "editlist.make_sequence")):
            b = H.tag(QtWidgets.QPushButton(text), name)
            b.setProperty("kind", "primary" if name == "editlist.make_sequence" else "")  # the one primary
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=name: self.ctx.run(n))
            top.addWidget(b)
        lay.addLayout(top)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.table = Rows(self)
        self.table.itemSelectionChanged.connect(self.show_words)
        self.table.itemDoubleClicked.connect(lambda *_: self.ctx.run("editlist.load"))
        self.table.itemClicked.connect(self.clicked)
        self.table.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu_rows)
        split.addWidget(self.table)
        self.view = Words(self)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.view)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        split.addWidget(self.scroll)
        split.setSizes([300, 160])
        lay.addWidget(split, 1)
        self.said = QtWidgets.QLabel()
        CT.dim(self.said)
        lay.addWidget(self.said)
        H.tag(root, "panel/editlist")
        EL.LISTENERS.append(self.read)
        W.LISTENERS.append(self.fixed)
        root.destroyed.connect(lambda *_: (self.read in EL.LISTENERS and EL.LISTENERS.remove(self.read),
                                           self.fixed in W.LISTENERS and W.LISTENERS.remove(self.fixed)))
        self.read()
        return root

    def on_event(self, event):
        if event.HasField("project") or (event.HasField("view") and event.view.key == "editbrain.edit_list"):
            self.read_timer.start()

    def fixed(self):
        """A transcript fixed (a speaker renamed, say): the rows and the words read again."""
        self.read()
        self.show_words()

    # The rows.

    def read(self):
        """The list as the project keeps it, shown again if it changed."""
        e = self.ctx.engine
        try:
            new = EL.rows(e)
        except Exception:  # noqa: BLE001  (no project)
            new = []
        if new == self.list and self.table.topLevelItemCount() == len(new):
            return
        chosen = set(self.chosen_ids())
        self.list = new
        ids = sorted({EL.source_id(r) for r in new} - set(self.names))
        if ids:
            try:
                seqs = {s["id"]: s["name"] for s in e.sequence_names()}
                self.names.update({o["id"]: o["props"].get("editbrain.name", "") for o in e.objects(ids=ids)})
                self.names.update({i: seqs[i] for i in ids if i in seqs})
            except Exception:  # noqa: BLE001
                pass
        self.filling = True
        try:
            self.table.clear()
            total = 0
            for n, r in enumerate(new, 1):
                f = EL.frame_of(r)
                tc = self.timecode
                dur = (r["out"] - r["in"]) // f
                total += dur * f
                tracks = ", ".join(r["tracks"]) if r.get("tracks") else "all"
                src = ("▤ " if "sequence" in r["source"] else "") + (self.names.get(EL.source_id(r)) or "?")
                who = ", ".join(r.get("speakers") or [])
                it = QtWidgets.QTreeWidgetItem([str(n), src, tc(r["in"], r), tc(r["out"], r, out=True), tc(dur * f, r, length=True), tracks, who, r.get("text", "")])
                it.setData(0, ID, r["id"])
                it.setToolTip(COLUMNS.index("Words"), r.get("text", ""))
                it.setFlags(it.flags() & ~QtCore.Qt.ItemFlag.ItemIsDropEnabled)
                self.table.addTopLevelItem(it)
                it.setSelected(r["id"] in chosen)
            for c in range(len(COLUMNS) - 1):
                self.table.resizeColumnToContents(c)
            secs = total / 705_600_000
            self.what.setText(f"<b>Edit list:</b> {len(new)} event{'s' if len(new) != 1 else ''}, {int(secs // 60)}:{int(secs % 60):02d}" if new
                              else "<b>Edit list:</b> empty")
        finally:
            self.filling = False
        self.list_speakers()
        self.show_words()

    # Speakers.

    def speakers(self):
        """The names of every speaker in the list, in the order first heard."""
        out = []
        for r in self.list:
            for s in r.get("speakers") or []:
                if s not in out:
                    out.append(s)
        return out

    def list_speakers(self):
        """The speaker list filled from the rows (hidden when no speakers were found), and
        the rows another speaker says hidden while one is shown."""
        names = self.speakers()
        if self.only_speaker is not None and self.only_speaker not in names:
            self.only_speaker = None
        b = self.speaker_box
        b.blockSignals(True)
        b.clear()
        b.addItem(TX.tr("Every speaker"), None)
        for name in names:
            b.addItem(TX.tr("Only {name}", name=name), name)
        b.setCurrentIndex(b.findData(self.only_speaker) if self.only_speaker is not None else 0)
        b.blockSignals(False)
        b.setVisible(bool(names))
        self.table.setColumnHidden(COLUMNS.index("Speakers"), not names)
        by = {r["id"]: r for r in self.list}
        for i in range(self.table.topLevelItemCount()):
            it = self.table.topLevelItem(i)
            r = by.get(it.data(0, ID)) or {}
            it.setHidden(self.only_speaker is not None and self.only_speaker not in (r.get("speakers") or []))

    @registry.panel_action("editlist.only_speaker", "Show one speaker's rows")
    def show_only_speaker(self, name=None):
        """Show only the rows one speaker says (`name`; empty or none: every row). The
        others are hidden, not removed: Make sequence still takes every row."""
        names = self.speakers()
        name = (name or "").strip()
        if name and name not in names:
            found = next((x for x in names if x.lower() == name.lower()), None)
            if found is None:
                raise RuntimeError(TX.tr("no speaker called {name} in the edit list", name=repr(name)))
            name = found
        self.only_speaker = name or None
        self.list_speakers()
        shown = sum(1 for i in range(self.table.topLevelItemCount()) if not self.table.topLevelItem(i).isHidden())
        self.ctx.say(TX.tr("Only {name}'s rows: {shown} of {n}", name=name, shown=shown, n=len(self.list)) if name else TX.tr("Every row"))

    def timecode(self, flicks, row, out=False, length=False):
        """A time of a row, as timecode at its rate (an out as its last frame in)."""
        f = EL.frame_of(row)
        num, den = row.get("rate") or (24000, 1001)
        fps = round(num / den)
        n = flicks // f - (1 if out else 0)
        if length:
            return f"{n // fps // 60}:{n // fps % 60:02d}:{n % fps:02d}"
        return f"{n // (fps * 3600) % 24:02d}:{n // (fps * 60) % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"

    def chosen_ids(self):
        return [it.data(0, ID) for it in self.table.selectedItems()]

    def chosen_rows(self):
        ids = set(self.chosen_ids())
        return [r for r in self.list if r["id"] in ids]

    def current_row(self):
        it = self.table.currentItem()
        rid = it.data(0, ID) if it is not None and it.isSelected() else None
        return next((r for r in self.list if r["id"] == rid), None)

    def clicked(self, item, column):
        """A row's words clicked: searched for in the Transcript panel, in what it shows."""
        if column == COLUMNS.index("Words") and not QtWidgets.QApplication.keyboardModifiers():
            self.ctx.run("editlist.find_in_transcript")

    @property
    def cadence(self):
        return W.toggle_on(self.ctx.engine, W.CADENCE)

    def reordered(self):
        """Rows dragged: the list kept in their new order."""
        order = [self.table.topLevelItem(i).data(0, ID) for i in range(self.table.topLevelItemCount())]
        by = {r["id"]: r for r in self.list}
        new = [by[i] for i in order if i in by]
        if [r["id"] for r in new] != [r["id"] for r in self.list]:
            EL.change(self.ctx.engine, op="move", ids=[r["id"] for r in new], to=0)  # the list as dropped

    # The chosen row's words (the words view's owner).

    def show_words(self):
        if self.filling:
            return
        r = self.current_row() if len(self.table.selectedItems()) == 1 else None
        key = (r["id"], r["in"], r["out"]) if r else None
        if r is None:
            self.rows, self.trs = [], {}
            self.empty_text = TX.tr("Choose a row to see its words.") if self.list else TX.tr("Empty. Choose words in the Transcript panel and Add to edit list.")
        else:
            try:
                self.trs, self.rows = EL.words_of(self.ctx.engine, r)
            except Exception as ex:  # noqa: BLE001
                self.trs, self.rows = {}, []
                self.ctx.say(str(ex))
            self.empty_text = TX.tr("No words: its clips have no transcript.") if not self.rows else ""
        if key != self.row_shown:
            self.chosen, self.anchor, self.cursor = set(), None, None
        self.row_shown = key
        self.view.lay_out()
        self.say_chosen()

    def head_text(self, r):
        return ""

    def choose(self, rows, anchor, cursor=None):
        self.chosen, self.anchor, self.cursor = set(rows), anchor, anchor if cursor is None else cursor
        self.view.update()
        self.say_chosen()

    def say_chosen(self):
        n = len(self.chosen)
        self.said.setText(TX.trn("{n} word chosen: Delete cuts it out of the row", "{n} words chosen: Delete cuts them out of the row", n) if n else "")

    def word(self, n):
        r = self.rows[n]
        return self.trs[r["media"]]["words"][r["index"]]

    def word_tip(self, n):
        w = self.word(n)
        return TX.tr("Taken out of the transcript") if not TS.said(w) else w["text"]

    def go(self, n):
        """The row loaded in the source monitor, and to the word."""
        r = self.current_row()
        if r is None:
            return
        self.load(r, at=self.rows[n]["start"])

    def menu(self, pos):
        n = len(self.chosen)
        m = M.Menu(self.ctx, "editlist.words", TX.tr("{n} words", n=n) if n != 1 else TX.tr("1 word"), help="panel/editlist", thing={"words": sorted(self.chosen)}, parent=self.view)
        m.command("editlist.cut_words", why=None if n else TX.tr("choose words first"))
        m.exec(pos)

    def type_over(self, n):
        pass

    # Loading.

    def load(self, r, at=None):
        """Row `r`'s source in the source monitor, marked in and out at it, parked at `at`
        (else its in)."""
        e = self.ctx.engine
        src = r["source"]
        e.set_monitor("source")
        if "sequence" in src:
            if src["sequence"] == self.ctx.monitors["record"].sequence:
                raise RuntimeError(TX.tr("it is in the record monitor: load another sequence there to see this one"))
            e.play_sequence(src["sequence"])
        else:
            e.play_clip(src["clip"])
        e.set_marks(EL.source_id(r), r["in"], r["out"])
        e.seek_frame((r["in"] if at is None else at) // EL.frame_of(r))

    def more_menu(self, at):
        """⋯: the rows' menu."""
        self.menu_rows(self.table.viewport().mapFromGlobal(at), at=at)
        return True

    def menu_rows(self, pos, at=None):
        it = self.table.itemAt(pos)
        if it is not None and not it.isSelected():
            self.table.setCurrentItem(it)
        rows = self.chosen_rows()
        n = len(rows)
        m = M.Menu(self.ctx, "editlist.rows", TX.tr("{n} events", n=n) if n != 1 else TX.tr("Event"), help="panel/editlist", thing={"rows": [r["id"] for r in rows]}, parent=self.table)
        none = None if n else TX.tr("choose rows first")
        m.command("editlist.load", why=None if n == 1 else TX.tr("choose one row"))
        m.command("editlist.find_in_transcript", why=None if n == 1 else TX.tr("choose one row"))
        if n == 1:
            r = rows[0]
            t = m.sub(TX.tr("Tracks"))
            have = EL.source_tracks(self.ctx.engine, r["source"])
            on = set(r.get("tracks") or have)
            t.do(TX.tr("All its tracks"), lambda: self.set_tracks(r, None), checked=not r.get("tracks"))
            t.sep()
            for name in have:
                t.do(name, lambda nm=name: self.set_tracks(r, sorted(on ^ {nm}, key=have.index) or None), checked=name in on)
        m.sep()
        m.command("editlist.cut", why=none)
        m.command("editlist.paste", why=None if EL.CUT else TX.tr("nothing cut"))
        m.command("editlist.remove", why=none)
        m.sep()
        m.command("editlist.make_sequence", why=None if self.list else TX.tr("the list is empty"))
        m.command("editlist.clear", why=None if self.list else TX.tr("the list is empty"))
        m.sep()
        st = self.ctx.engine.edit_list()
        m.command("editlist.undo", why=None if st["undo"] else TX.tr("nothing to undo"))
        m.command("editlist.redo", why=None if st["redo"] else TX.tr("nothing undone"))
        m.exec(at or self.table.viewport().mapToGlobal(pos))

    def set_tracks(self, row, tracks):
        EL.change(self.ctx.engine, op="tracks", id=row["id"], tracks=tracks or ())

    # Its commands.

    @registry.panel_action("editlist.remove", "Remove from the edit list")
    def remove(self):
        """With words chosen under the list: cut them out of the row. Else remove the
        chosen rows from the list."""
        if self.chosen and self.view.hasFocus():
            return self.cut_words()
        rows = self.chosen_rows()
        if not rows:
            raise RuntimeError(TX.tr("choose rows in the edit list"))
        EL.change(self.ctx.engine, op="remove", ids=[r["id"] for r in rows])

    @registry.panel_action("editlist.cut", "Cut from the edit list")
    def cut(self):
        """With words chosen under the list: cut them out of the row. Else cut the chosen
        rows, to paste elsewhere in the list (Ctrl+V)."""
        if self.chosen and self.view.hasFocus():
            return self.cut_words()
        rows = self.chosen_rows()
        if not rows:
            raise RuntimeError(TX.tr("choose rows in the edit list"))
        EL.CUT[:] = rows
        EL.change(self.ctx.engine, op="remove", ids=[r["id"] for r in rows])
        self.ctx.say(TX.trn("Cut {n} event: Ctrl+V pastes after the row chosen", "Cut {n} events: Ctrl+V pastes after the row chosen", len(rows)))

    @registry.panel_action("editlist.paste", "Paste into the edit list")
    def paste(self):
        """The rows cut, after the row chosen (else at the end)."""
        if not EL.CUT:
            raise RuntimeError(TX.tr("nothing cut: Ctrl+X cuts rows"))
        r = self.current_row()
        at = next((n + 1 for n, x in enumerate(self.list) if r and x["id"] == r["id"]), len(self.list))
        EL.change(self.ctx.engine, op="insert", rows=EL.CUT, at=at)

    @registry.panel_action("editlist.cut_words", "Cut the chosen words out of the row")
    def cut_words(self):
        """The words chosen under the list cut out of their row: at its start or end that
        trims it, in its middle it splits in two round them (each new end in the pause
        beside the words kept, so none is clipped)."""
        r = self.current_row()
        if r is None or not self.chosen:
            raise RuntimeError(TX.tr("choose a row, then words of it below"))
        if len(self.chosen) >= len(self.rows):
            raise RuntimeError(TX.tr("that is every word of it: Delete on the row removes it"))
        EL.change(self.ctx.engine, op="cut_words", id=r["id"], words=sorted(self.chosen))
        self.chosen = set()

    @registry.panel_action("editlist.load", "Load the edit list row into the source monitor")
    def load_chosen(self):
        """The chosen row's clip (or sequence) into the source monitor, marked in and out at
        the row, parked at its in."""
        r = self.current_row()
        if r is None:
            raise RuntimeError(TX.tr("choose a row in the edit list"))
        self.load(r)

    @registry.panel_action("editlist.find_in_transcript", "Find the row's words in the Transcript panel")
    def find_in_transcript(self):
        """The chosen row's words into the Transcript panel's search box, searched for in
        what it shows: load another take, click the line, see where it says it. (Also a
        click on a row's words.)"""
        r = self.current_row()
        if r is None:
            raise RuntimeError(TX.tr("choose a row in the edit list"))
        h = self.ctx._shell.widgets.get("transcript")
        if h is None or h.instance is None:
            self.ctx.run("window.transcript")
            h = self.ctx._shell.widgets.get("transcript")
        if h is not None and h.instance is not None:
            self.ctx._shell.show_panel("transcript")
            h.instance.set_search(r.get("text", ""))

    @registry.panel_action("editlist.clear", "Clear the edit list")
    def clear(self):
        """Every row out of the list (Ctrl+Z brings them back)."""
        EL.change(self.ctx.engine, op="clear")

    @registry.panel_action("editlist.undo", "Undo the last edit list change")
    def undo(self):
        """Undo the last change to the edit list: a row added, moved, cut or removed,
        words cut, tracks chosen."""
        label = self.ctx.engine.edit_list()["undo"]
        EL.change(self.ctx.engine, op="undo")
        self.ctx.say(TX.tr("Undid: {label}", label=label))

    @registry.panel_action("editlist.redo", "Redo the edit list change undone")
    def redo(self):
        """Redo the edit list change last undone."""
        label = self.ctx.engine.edit_list()["redo"]
        EL.change(self.ctx.engine, op="redo")
        self.ctx.say(TX.tr("Redid: {label}", label=label))


