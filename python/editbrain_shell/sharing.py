"""Working together: who holds each bin and sequence, and what to do about it.

Two colors mean one thing each, the same everywhere: green, yours (you hold it and can
change it); red, someone else's (hover says who, on which machine, since when). No color,
nobody has it. They show on the bins tree, the bin tabs, a sequence's line or frame in its
bin, and the People list.

Opening a bin holds it; closing it lets go. A sequence is held while it is in the record
monitor; one someone else holds goes to the source monitor instead, to cut from, never
into. A bin someone else holds opens read-only, saying who has it, with Ask … for it;
when they close it, it says so with Open for editing. Asks for what you hold come with
Give it and Keep it. Idle release (a project setting) and who changed it are told here
too.
"""

import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import actions as A
from . import projects as P
from .actions import action

ASK_SHOWN_S = 20  # how long a notice no one answers stays


def when(secs):
    """Unix seconds as people read them: the time today, else the date."""
    if not secs:
        return ""
    lt, now = time.localtime(secs), time.localtime()
    return time.strftime("%H:%M" if lt[:3] == now[:3] else "%d %b %Y %H:%M", lt)


def held_text(h):
    """ "open by Sam on dell since 14:02" """
    return TX.tr("open by {user} on {machine} since {when}", user=h.user, machine=h.machine, when=when(h.since))


class Notice(QtWidgets.QFrame):
    """A line saying what happened, with a button or two: in a bin over its clips, or in
    the main window's status bar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(11, 4, 8, 4)
        self.label = QtWidgets.QLabel()
        self.label.setWordWrap(True)
        lay.addWidget(self.label, 1)
        self.buttons, self.fns = [], [None, None]
        for i in range(2):
            b = QtWidgets.QPushButton()
            b.hide()
            b.clicked.connect(lambda _=False, i=i: self.fns[i] and self.fns[i]())
            lay.addWidget(b)
            self.buttons.append(b)
        self.close_button = QtWidgets.QToolButton(text="✕", autoRaise=True)
        self.close_button.setToolTip(TX.tr("Dismiss"))
        self.close_button.clicked.connect(self.dismiss)
        lay.addWidget(self.close_button)
        self.kind = None
        self.hide()

    def say(self, kind, text, buttons=(), closable=True, theme=None):
        """Show `text` with `buttons` [(label, fn)], tinted for `kind` ("yours", "locked"
        or None)."""
        self.kind = kind
        self.label.setText(text)
        for i, (b, spec) in enumerate(zip(self.buttons, list(buttons) + [None] * 2)):
            self.fns[i] = spec[1] if spec else None
            if spec is None:
                b.hide()
                continue
            b.setText(spec[0])
            b.show()
        self.close_button.setVisible(closable)
        if theme is not None:
            self.theme = theme
        for b in self.buttons:
            b.setProperty("kind", "")
        if buttons:
            self.buttons[0].setProperty("kind", "primary")  # one primary, the first
        self.update()
        self.show()

    def paintEvent(self, _):
        """A banner (docs/design-guide.md, rule 7): raised, a 3 px stripe in the color of
        whose it is (green yours, red someone else's)."""
        t = getattr(self, "theme", None)
        if t is None:
            return
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("raised"))
        p.fillRect(QtCore.QRect(0, 0, 3, self.height()), t.color(self.kind if self.kind in ("yours", "locked") else "info"))
        p.setPen(t.color("line"))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    def dismiss(self):
        self.kind = None
        self.hide()


class Holds(QtCore.QObject):
    """Who holds what in the open project, as the engine's status says it, and the
    notices that follow from changes to it."""
    changed = QtCore.Signal()

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.held = {}  # id -> Held
        self.working = []
        self.asks_seen = set()  # (id, machine_id, pid) of asks already shown
        self.answers_seen = set()
        self.idle_release = None  # (on, minutes, by, at)
        self.idle = False
        self.notice = None  # the status bar's, made the first time
        self.timer = QtCore.QTimer(self, singleShot=True, interval=ASK_SHOWN_S * 1000)
        self.timer.timeout.connect(lambda: self.notice and self.notice.kind == "ask" and self.notice.dismiss())

    def bar(self):
        if self.notice is None:
            self.notice = Notice()
            self.shell.windows[0].statusBar().addPermanentWidget(self.notice)
        return self.notice

    def me(self):
        return next((w for w in self.working if w.me), None)

    def state(self, oid):
        """"yours", "locked" or None."""
        h = self.held.get(oid)
        if h is None:
            return None
        return "yours" if h.ours else "locked"

    def holder(self, oid):
        h = self.held.get(oid)
        return None if h is None or h.ours else h

    def tip(self, oid, name=None):
        h = self.held.get(oid)
        if h is None:
            return ""
        name = name or h.name
        if h.ours:
            return TX.tr("{name} is yours: you can change it", name=name)
        if h.stale:
            return TX.tr("{name} is {held}. Their engine seems to have stopped: Take over… to change it", name=name, held=held_text(h))
        return TX.tr("{name} is {held}. You can play, mark and cut from it. To change it, ask {user} for it, or duplicate what you need into a bin of yours",
                     name=name, held=held_text(h), user=h.user)

    def follow(self, st):
        """From a status event: what changed is told, and every mark drawn again."""
        held = {h.id: h for h in st.holds}
        before = self.held
        self.working = list(st.working)
        key = lambda d: {k: (h.ours, h.stale, h.machine_id, h.pid) for k, h in d.items()}  # noqa: E731
        changed = key(held) != key(before)
        self.held = held
        if changed:
            # Something someone else held, open here, now free: say so on it.
            for oid, h in before.items():
                if not h.ours and oid not in held:
                    self.came_free(oid, h)
            self.changed.emit()
            self.tabs()
        self.follow_asks(st)
        ir = st.idle_release if st.HasField("idle_release") else None
        now = (ir.on, ir.minutes, ir.by, ir.at) if ir is not None else None
        if self.idle_release is not None and now is not None and now != self.idle_release and now[3] != self.idle_release[3]:
            me = self.me()
            if ir.by and (me is None or ir.by != me.user):
                self.shell.say(TX.trn("{by} set idle release to {n} minute", "{by} set idle release to {n} minutes", ir.minutes, by=ir.by) if ir.on else TX.tr("{by} turned idle release off", by=ir.by))
        self.idle_release = now
        if st.idle and not self.idle:
            self.shell.say(TX.tr("Idle: you let go of your bins and sequences. Your next change takes each back if it's still free"))
        self.idle = st.idle

    def tabs(self):
        """Each bin's tab drawn again, its tip saying who holds it."""
        sh = self.shell
        for pid, w in list(sh.widgets.items()):
            if not pid.startswith("bin-"):
                continue
            g = sh.group_of(pid)
            if g is None:
                continue
            i = g.indexOf(w)
            if i >= 0:
                try:
                    g.setTabToolTip(i, self.tip(int(pid[4:])))
                except ValueError:
                    pass
            g.tabBar().update()

    def came_free(self, oid, h):
        b = self.shell.widgets.get(f"bin-{oid}")
        inst = getattr(b, "instance", None) if b is not None else None
        if inst is not None and hasattr(inst, "came_free"):
            inst.came_free(h)

    def follow_asks(self, st):
        for a in st.asks:
            k = (a.id, a.machine_id, a.pid)
            if a.mine:
                if a.answer and (k, a.answer) not in self.answers_seen:
                    self.answers_seen.add((k, a.answer))
                    h = self.held.get(a.id)
                    if a.answer == "kept":
                        self.shell.say(TX.tr("{name}: they're keeping it for now", name=a.name))
                    elif a.answer == "given" and h is not None and h.ours:
                        self.shell.say(TX.tr("{name} is yours now", name=a.name))
                continue
            if a.answer or k in self.asks_seen:
                continue
            self.asks_seen.add(k)
            self.ask_shown(a)

    def ask_shown(self, a):
        e = self.shell.engine

        def answer(give):
            try:
                e.answer_ask(a.id, a.machine_id, a.pid, give)
            except Exception as ex:  # noqa: BLE001
                self.shell.say(f"answering: {ex}")
            self.bar().dismiss()
        n = self.bar()
        n.say("ask", TX.tr("{user} would like {name}", user=a.user, name=a.name), [(TX.tr("Give it"), lambda: answer(True)), (TX.tr("Keep it"), lambda: answer(False))],
              theme=self.shell.theme)
        n.setStyleSheet(f"Notice {{ border-top: 3px solid {self.shell.theme.color('locked').name()}; }}")
        self.timer.start()


def holds(shell):
    """The shell's tracker, made the first time."""
    h = getattr(shell, "holds", None)
    if h is None:
        h = shell.holds = Holds(shell)
    return h


def hold(ctx, oid):
    """Hold a bin or sequence: None if done, else why not (someone else holds it)."""
    try:
        ctx.engine.hold(oid)
        return None
    except Exception as ex:  # noqa: BLE001
        return str(ex)


def let_go(ctx, oid):
    try:
        ctx.engine.let_go(oid)
    except Exception:  # noqa: BLE001  (no project, or it is gone)
        pass


def record_changed(shell, old, new):
    """The record monitor showing another sequence: the one before let go of, the new one
    held, or, held by someone else, put into the source monitor to cut from, the record
    monitor going back to what it had."""
    ctx = A.Context(shell, None)
    if old:
        let_go(ctx, old)
    if not new:
        return
    why = hold(ctx, new)
    if why is None:
        return
    e = shell.engine
    try:
        e.set_monitor("source")
        e.play_sequence(new)
        if old:
            e.set_monitor("record")
            e.play_sequence(old)
            hold(ctx, old)
    except Exception as ex:  # noqa: BLE001
        shell.say(f"{why}: {ex}")
        return
    shell.say(TX.tr("{why}: in the source monitor, to cut from. To change it, duplicate it into a bin of yours", why=why))


def _chosen(ctx, oid):
    """The bin or sequence an action is for: given, else the bin open in front (or chosen
    in the tree), else the chosen sequence in it."""
    if oid:
        return int(oid)
    inst = _front(ctx, "bin")
    if inst is not None:
        seqs = [i for i in inst.chosen() if inst.by_id.get(i, {}).get("kind") == "sequence"]
        return seqs[0] if seqs else inst.bin
    tree = _front(ctx, "bins")
    if tree is not None and tree.chosen():
        return tree.chosen()[0]
    raise RuntimeError(TX.tr("choose a bin or sequence"))


def _front(ctx, kind):
    """The panel of `kind` the action came from, else the one of that kind used last."""
    pid = ctx.panel["id"] if ctx.panel is not None and ctx.panel.get("kind") == kind else ctx.shell.last_focused.get(kind)
    host = ctx.shell.widgets.get(pid) if pid else None
    return getattr(host, "instance", None) if host is not None else None


def _name(ctx, oid):
    h = holds(ctx.shell).held.get(oid)
    if h is not None:
        return h.name
    o = ctx.engine.objects(ids=[oid])
    if o:
        return o[0]["props"].get("editbrain.name", "it")
    s = next(iter(ctx.engine.project(sequences=[oid]).get("sequences") or []), None)
    return s["name"] if s else "it"


@action("sharing.open_for_editing", "Open for editing")
def open_for_editing(ctx, oid=None):
    """Hold the bin or sequence (the bin in front, else the chosen one), so you can change
    it: refused while someone else has it, saying who."""
    oid = _chosen(ctx, oid)
    why = hold(ctx, oid)
    if why is not None:
        raise RuntimeError(why)
    ctx.shell.say(TX.tr("{name} is yours: you can change it", name=_name(ctx, oid)))


@action("sharing.ask", "Ask for it")
def ask(ctx, oid=None):
    """Ask whoever holds the bin or sequence for it: they see it with Give it and Keep it.
    With no answer after 3 minutes and their machine idle for 1, it comes by itself."""
    oid = _chosen(ctx, oid)
    h = holds(ctx.shell).holder(oid)
    if h is None:
        raise RuntimeError(TX.tr("nobody else has {name}: Open for editing", name=_name(ctx, oid)))
    ctx.engine.ask_for(oid)
    ctx.shell.say(TX.tr("Asked {user} for {name}", user=h.user, name=h.name))


@action("sharing.take_over", "Take over…")
def take_over(ctx, oid=None, sure=False):
    """Take a bin or sequence from an engine that has stopped (its heartbeat still for 2
    minutes). Asks first (sure: no question)."""
    oid = _chosen(ctx, oid)
    h = holds(ctx.shell).holder(oid)
    if h is None:
        return open_for_editing(ctx, oid)
    if not h.stale:
        raise RuntimeError(TX.tr("{name} is {held}, their engine still running: ask {user} for it", name=h.name, held=held_text(h), user=h.user))
    if not sure and ctx.shell.ask(TX.tr("Take over {name}? It is {held}, and that engine seems to have stopped. "
                                        "If it is still running there, its next changes to it will be refused.", name=h.name, held=held_text(h)), {"take": TX.tr("Take over")}) != "take":
        return
    ctx.engine.hold(oid, take_over=True)
    ctx.shell.say(TX.tr("{name} is yours now", name=h.name))


class DuplicateDialog(QtWidgets.QDialog):
    """Duplicate a sequence into a bin of mine: its name, the bin (yours or a free one,
    or a new one), and whether to open it in the timeline."""

    def __init__(self, parent, ctx, seq, name):
        super().__init__(parent)
        self.ctx, self.seq = ctx, seq
        hs = holds(ctx.shell)
        self.setWindowTitle(TX.tr("Duplicate {name} into a bin of mine", name=name))
        lay = QtWidgets.QVBoxLayout(self)
        h = hs.holder(seq)
        about = QtWidgets.QLabel(TX.tr("A copy of {user}'s sequence as it is now, yours to change. "
                                       "It joins the same family of versions, so Compare can show yours against theirs.", user=h.user) if h
                                 else TX.tr("A copy of the sequence as it is now, yours to change. "
                                            "It joins the same family of versions, so Compare can show yours against theirs."))
        about.setWordWrap(True)
        lay.addWidget(about)
        me = hs.me()
        lay.addWidget(QtWidgets.QLabel(TX.tr("Name")))
        self.name = QtWidgets.QLineEdit(f"{name} ({me.user})" if me else f"{name} copy")
        lay.addWidget(self.name)
        lay.addWidget(QtWidgets.QLabel(TX.tr("Into")))
        self.bins = QtWidgets.QListWidget()
        bins = [o for o in ctx.engine.objects(kinds=["editbrain.bin"]) if not o["props"].get("editbrain.trash") and not o["props"].get("editbrain.scene_of")]
        mine = [b for b in bins if hs.state(b["id"]) == "yours"]
        free = [b for b in bins if hs.state(b["id"]) is None]
        theirs = [b for b in bins if hs.state(b["id"]) == "locked"]
        for b, yours in [(b, True) for b in mine] + [(b, False) for b in free]:
            tag = TX.tr("You") if yours else TX.tr("free: becomes yours")
            it = QtWidgets.QListWidgetItem(f"{b['props'].get('editbrain.name', 'Bin')}    {tag}")
            it.setData(QtCore.Qt.ItemDataRole.UserRole, b["id"])
            if yours:
                it.setForeground(ctx.shell.theme.color("yours"))
            self.bins.addItem(it)
        new = QtWidgets.QListWidgetItem(TX.tr("New bin…"))
        new.setData(QtCore.Qt.ItemDataRole.UserRole, 0)
        self.bins.addItem(new)
        self.bins.setCurrentRow(0)
        lay.addWidget(self.bins)
        if theirs:
            n = QtWidgets.QLabel(TX.tr("Only bins you hold or nobody holds are listed: {bins} aren't.",
                                       bins=", ".join(f"{b['props'].get('editbrain.name', 'Bin')} ({hs.held[b['id']].user})" for b in theirs)))
            n.setWordWrap(True)
            lay.addWidget(n)
        self.open_it = QtWidgets.QCheckBox(TX.tr("Open it in the timeline"))
        self.open_it.setChecked(True)
        lay.addWidget(self.open_it)
        bb = QtWidgets.QDialogButtonBox()
        bb.addButton(TX.tr("Duplicate"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def duplicate_into(ctx, seq, name, into, open_it=True):
    """The copy of `seq` named `name`, put into bin `into` (0: a new bin named after it),
    that bin held; opened in the record monitor if `open_it`. Returns the copy's id."""
    e = ctx.engine
    if into and hold(ctx, into) is not None:
        raise RuntimeError(hold(ctx, into))
    copy = e.new_version(seq, name, bin=into, new_bin="" if into else f"{name} bin")
    if open_it:
        e.set_monitor("record")
        e.play_sequence(copy)
    return copy


@action("sharing.duplicate_mine", "Duplicate into a bin of mine…")
def duplicate_mine(ctx, oid=None, name=None, into=None, open_it=True):
    """A copy of the chosen sequence (often one someone else holds), yours to change, in
    a bin you hold or a free one (or a new bin), a new version in its family. Asks the
    name and bin unless both are given."""
    oid = _chosen(ctx, oid)
    seq_name = _name(ctx, oid)
    if name is None or into is None:
        d = DuplicateDialog(QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0], ctx, oid, seq_name)
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        name = d.name.text().strip() or f"{seq_name} copy"
        it = d.bins.currentItem()
        into = it.data(QtCore.Qt.ItemDataRole.UserRole) if it is not None else 0
        open_it = d.open_it.isChecked()
    copy = duplicate_into(ctx, oid, name, int(into), open_it)
    ctx.shell.say(TX.tr("{name} is yours", name=name))
    return copy


class PeopleDialog(QtWidgets.QDialog):
    """Who has worked on a project, who is working in it now and what each holds; free
    what a stopped engine left."""

    def __init__(self, parent, ctx, path):
        super().__init__(parent)
        self.ctx, self.path = ctx, path
        self.setWindowTitle(TX.tr("People · {project}", project=P.name_of(path)))
        self.resize(620, 340)
        lay = QtWidgets.QVBoxLayout(self)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels([TX.tr("Who"), TX.tr("Machine"), TX.tr("Holds"), TX.tr("Last")])
        self.list.setRootIsDecorated(False)
        lay.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        self.free = QtWidgets.QPushButton(TX.tr("Free their locks…"))
        self.free.clicked.connect(self.free_locks)
        row.addWidget(self.free)
        self.remove = QtWidgets.QPushButton(TX.tr("Take off the list"))
        self.remove.clicked.connect(self.take_off)
        row.addWidget(self.remove)
        row.addStretch(1)
        close = QtWidgets.QPushButton(TX.tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.list.itemSelectionChanged.connect(self.enable)
        self.fill()

    def fill(self):
        d = self.ctx.engine.people(self.path)
        self.data = d
        working = d.get("working", [])
        others = [w for w in working if not w["me"]]
        self.head.setText(TX.tr("Working now: {people}", people=", ".join(TX.tr("{user} on {machine}", user=w["user"], machine=w["machine"]) for w in working)) if working else TX.tr("No one has it open now."))
        self.list.clear()
        th = self.ctx.shell.theme
        rows = [(w, None) for w in working] + [(None, p) for p in d["people"] if not p["holding"]]
        for w, p in rows:
            if w is not None:
                held = ", ".join(f"{'Bin' if h['kind'] == 'bin' else 'Sequence'} · {h['name'] or h['id']}" for h in w["holds"]) or "nothing"
                last = TX.tr("its engine seems to have stopped") if w["stale"] else f"since {when(w['since'])}"
                it = QtWidgets.QTreeWidgetItem([w["user"] + ("  (you)" if w["me"] else ""), w["machine"], held, last])
                it.setForeground(2, th.color("yours" if w["me"] else "locked"))
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, {"working": w})
            else:
                it = QtWidgets.QTreeWidgetItem([p["user"] + ("  (you)" if p["me"] else ""), p["machine"], "", when(p["last"])])
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, {"person": p})
            self.list.addTopLevelItem(it)
        for c in range(4):
            self.list.resizeColumnToContents(c)
        self.free.setVisible(bool(others))
        self.enable()

    def picked(self):
        it = self.list.currentItem() if self.list.selectedItems() else None
        return it.data(0, QtCore.Qt.ItemDataRole.UserRole) if it is not None else None

    def enable(self):
        p = self.picked() or {}
        w = p.get("working")
        self.free.setEnabled(bool(w) and w["stale"] and not w["me"])
        self.free.setToolTip(TX.tr("Once their engine has stopped: its heartbeat still for 2 minutes") if w and not w["stale"] else "")
        self.remove.setEnabled("person" in p)

    def free_locks(self):
        w = (self.picked() or {}).get("working")
        if not w:
            return
        try:
            self.ctx.engine.free_project_lock(self.path, w["machine_id"], w["pid"])
        except Exception as ex:  # noqa: BLE001
            self.ctx.shell.say(TX.tr("free their locks: {problem}", problem=ex))
        self.fill()

    def take_off(self):
        p = (self.picked() or {}).get("person")
        if not p:
            return
        try:
            self.ctx.engine.remove_person(p["machine_id"], p["user"], self.path)
        except Exception as ex:  # noqa: BLE001
            self.ctx.shell.say(TX.tr("take off the list: {problem}", problem=ex))
        self.fill()


def open_path(ctx):
    p = ctx.engine.project(header=True)
    if not p.get("open"):
        raise RuntimeError(TX.tr("no project is open"))
    return p["path"]


@action("project.people", "People…")
def people(ctx, path=None):
    """Who has worked on a project (path; else the one chosen in the Projects and libraries window, or
    the open one), who is working in it now and what each holds: free what a machine
    whose engine has stopped left held, or take someone off the list."""
    if path is None:
        try:
            path = P.chosen(ctx)
        except Exception:  # noqa: BLE001
            path = open_path(ctx)
    d = PeopleDialog(QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0], ctx, path)
    d.exec()
    return d
