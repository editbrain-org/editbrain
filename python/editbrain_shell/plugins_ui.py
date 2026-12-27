"""Third-party audio plugins in the shell (docs/compositing-audio-spec.md, step 10): the Add insert chooser
(built-in effects and plugins, searched), the commands for a plugin insert (reload one
that stopped, replace one that is missing), scanning, Settings ▸ Plugins, and saying when
a plugin stops.

A plugin runs in a process of its own (editbrain-plughost), so one that crashes stops
only itself: its insert lets the sound through and says it stopped until it is reloaded.
Everything goes through the engine's commands (ScanPlugins, ReloadInsert and the rest)."""

import os
import weakref

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import inserts_ui as IU
from editbrain_shell import menus as M
from editbrain_shell.actions import action

FORMATS = [("all", TX.tr_later("All")), ("native", TX.tr_later("Built in")), ("clap", "CLAP"), ("lv2", "LV2"), ("vst3", "VST3")]
FORMAT_NAMES = {"clap": "CLAP", "lv2": "LV2", "vst3": "VST3", "native": TX.tr_later("built in")}
PRESETS, BUILT_IN, PLUGINS = TX.tr_later("Chain presets"), TX.tr_later("Built in"), TX.tr_later("Plugins")  # the browser's groups

# Plugin inserts that stopped, by slot ("<owner>/<insert id>"): from status.
_stopped = {}
_editing = set()
_lists = weakref.WeakSet()


def is_plugin(kind):
    return (kind or "").startswith("plugin:")


def format_of(kind):
    return kind.split(":")[1] if is_plugin(kind) else "native"


def slot_of(target, bus, insert):
    return f"{target}/{bus}/{insert}" if bus else f"{target}/{insert}"


def plain_why(why):
    """Why a plugin stopped, in words: it crashed, or stopped answering."""
    w = (why or "").lower()
    if "signal" in w or "ended" in w:
        return TX.tr("It crashed")
    if "timed out" in w or "would block" in w or "temporarily" in w:
        return TX.tr("It stopped answering")
    return TX.tr("It stopped")


def stopped(target, bus, insert):
    """Why the plugin in this insert stopped, or None."""
    return _stopped.get(slot_of(target, bus, insert))


def watch(lst):
    """An insert list to show again when a plugin stops or plugins come and go."""
    _lists.add(lst)


def refresh_lists():
    for lst in list(_lists):
        try:
            lst.shape = None
            lst.show_for(lst.target, lst.bus)
        except RuntimeError:  # its widget gone
            pass


def follow(shell, st):
    """Status: a plugin that stopped is said once (the status bar), and the insert lists
    show it."""
    editing = set(getattr(st, "plugins_editing", []))
    if editing != _editing:
        # A window opened or closed (closed by hand, say): the rows' Window buttons follow.
        _editing.clear()
        _editing.update(editing)
        refresh_lists()
    now = {}
    for line in getattr(st, "plugins_stopped", []):
        slot, kind, why = (line.split("|", 2) + ["", ""])[:3]
        now[slot] = why
    if now == _stopped:
        return
    new = [s for s in now if s not in _stopped]
    _stopped.clear()
    _stopped.update(now)
    for line in getattr(st, "plugins_stopped", []):
        slot, kind, why = (line.split("|", 2) + ["", ""])[:3]
        if slot in new:
            shell.say(TX.tr("{name} stopped working: {why}. It is bypassed; Reload it in its insert", name=IU.kind_title(shell.engine, kind), why=plain_why(why).lower()))
    refresh_lists()


# The commands.

def _after_scan(ctx, then=None):
    """When the scan running ends: the effect list read again, the lists shown again, and
    what it found said."""
    sh = IU.shell_of(ctx)
    timer = QtCore.QTimer(sh.windows[0] if getattr(sh, "windows", None) else None)

    def tick():
        try:
            p = ctx.engine.plugins(brief=True)
        except Exception:  # noqa: BLE001
            timer.stop()
            return
        if p["scanning"]:
            return
        timer.stop()
        _read["v"] = None
        IU._KINDS.clear()
        refresh_lists()
        n = len(p["plugins"])
        sh.say(f"{n} plugin{'s' if n != 1 else ''} found" + (f"; {len(p['failed'])} failed" if p["failed"] else ""))
        if then:
            then(p)
    timer.timeout.connect(tick)
    timer.start(200)
    return timer


@action("plugins.scan", "Scan for plugins")
def scan(ctx):
    """Look through the plugin folders for new or changed plugins (CLAP, LV2, VST3), in the
    background: each is tried in a process of its own, so one that crashes is listed as
    failed and skipped. Settings ▸ Plugins has the folders."""
    ctx.engine.scan_plugins()
    IU.shell_of(ctx).say(TX.tr("Looking for plugins…"))
    _after_scan(ctx)


@action("plugins.scan_all", "Scan every plugin again")
def scan_all(ctx):
    """Try every plugin file again, not only the new and changed ones."""
    ctx.engine.scan_plugins(all=True)
    IU.shell_of(ctx).say(TX.tr("Looking at every plugin again…"))
    _after_scan(ctx)


@action("plugins.retry_failed", "Try the failed plugins again")
def retry_failed(ctx):
    """Scan again each plugin file that failed (after updating it, say)."""
    failed = ctx.engine.plugins(brief=True)["failed"]
    if not failed:
        IU.shell_of(ctx).say(TX.tr("No plugin failed its scan"))
        return
    # One at a time: the engine runs one scan at once.
    todo = [f["path"] for f in failed]

    def next_one(_=None):
        if todo:
            ctx.engine.scan_plugins(file=todo.pop(0))
            _after_scan(ctx, next_one)
    next_one()


@action("audio.reload_insert", "Reload plugin")
def reload_insert(ctx, target=0, bus="", insert=""):
    """Start a plugin insert that stopped again, from its settings and state (its process
    crashed or stopped answering; the sound went past it meanwhile)."""
    if target and insert:
        got = ctx.engine.reload_insert(target, insert, bus=bus)
        _stopped.pop(slot_of(target, bus, insert), None)
        refresh_lists()
        if got.get("stopped"):
            IU.shell_of(ctx).say(TX.tr("It stopped again: {stopped}", stopped=got['stopped']))


@action("audio.plugin_window", "Plugin window")
def plugin_window(ctx, target=0, bus="", insert=""):
    """Open a plugin insert's own window (its editor), floating over editbrain; again, close
    it. Changes made in it are kept with the insert, one undo step a drag."""
    if not (target and insert):
        return
    e = ctx.engine
    row = next((i for i in e.inserts(target, bus=bus)["inserts"] if i["id"] == insert), None)
    if row is None:
        return
    if row.get("editor"):
        e.close_plugin_editor(target, insert, bus=bus)
    else:
        sh = IU.shell_of(ctx)
        xid = 0
        try:
            xid = int(sh.windows[0].winId())
        except Exception:  # noqa: BLE001
            pass
        e.open_plugin_editor(target, insert, bus=bus, title=f"{row['name']} · {IU.owner_name(ctx, target, bus)}", transient_for=xid)
    refresh_lists()


@action("audio.replace_insert", "Replace insert…")
def replace_insert(ctx, target=0, bus="", insert=""):
    """Put another effect in an insert's place (a plugin this machine hasn't got, say): the
    Add insert list, and the chosen one goes where it was."""
    if target and insert:
        sh = IU.shell_of(ctx)
        open_chooser(ctx, target, bus, QtGui.QCursor.pos(), replace=insert, parent=sh.windows[0] if getattr(sh, "windows", None) else None)


def replace(ctx, target, bus, insert, kind):
    """`insert` swapped for a new `kind` at its place, one undo step (AddInsert's replace)."""
    e = ctx.engine
    new = e.add_insert(target, kind, bus=bus, replace=insert, label=TX.tr("Replace with {what}", what=IU.kind_title(e, kind)))
    IU.edit_insert(ctx, target=target, bus=bus, insert=new)


@action("plugins.settings", "Plugin settings…")
def plugin_settings(ctx):
    """Settings ▸ Plugins: what was found, the folders looked through, those that failed."""
    from editbrain_shell import settings as ST
    ST.open_settings(ctx, area="Plugins")  # not text


_read = {"at": 0.0, "v": None}


def plugins_now(ctx):
    """GetPlugins without the plugins' settings, read at most once a second (Settings' rows
    each ask)."""
    import time
    now = time.monotonic()
    if _read["v"] is None or now - _read["at"] > 1.0:
        _read["v"], _read["at"] = ctx.engine.plugins(brief=True), now
    return _read["v"]


def summary(ctx):
    """What the last scan found, for Settings."""
    try:
        p = plugins_now(ctx)
    except Exception:  # noqa: BLE001
        return ""
    by = {}
    for x in p["plugins"]:
        by[x["format"]] = by.get(x["format"], 0) + 1
    n = len(p["plugins"])
    parts = [f"{by[f]} {FORMAT_NAMES[f]}" for f in ("clap", "lv2", "vst3") if by.get(f)]
    head = TX.trn("{n} plugin: {formats}", "{n} plugins: {formats}", n, formats=", ".join(parts)) if parts else TX.trn("{n} plugin", "{n} plugins", n)
    if p["scanning"]:
        return head + " · " + TX.tr("looking now…")
    if not p["scanned"]:
        return head + " · " + TX.tr("not scanned yet")
    when = QtCore.QDateTime.fromSecsSinceEpoch(int(p["scanned"])).toString("d MMM, hh:mm")  # not text
    return head + " · " + TX.tr("last scanned {when}", when=when) + (" · " + TX.tr("{count} failed", count=len(p["failed"])) if p["failed"] else "")


def failed_summary(ctx):
    """The plugins that failed their scan, each with why."""
    try:
        failed = plugins_now(ctx)["failed"]
    except Exception:  # noqa: BLE001
        return ""
    if not failed:
        return TX.tr("None")
    def name(key):
        word = FORMAT_NAMES.get(key, key)
        return TX.tr(word)
    return "\n".join(f"{os.path.basename(f['path'])} ({name(f['format'])}): {f['error']}" for f in failed)


def user_folders(ctx, fmt):
    try:
        return [x["folder"] for x in plugins_now(ctx)["folders"][fmt] if not x["standard"]]
    except Exception:  # noqa: BLE001
        return []


def standard_folders(ctx, fmt):
    try:
        return [x["folder"] for x in plugins_now(ctx)["folders"][fmt] if x["standard"]]
    except Exception:  # noqa: BLE001
        return []


# The chooser.

HEAD = QtCore.Qt.ItemDataRole.UserRole
ENTRY = QtCore.Qt.ItemDataRole.UserRole + 1


class Rows(QtWidgets.QStyledItemDelegate):
    """A chooser row: its name, then (right) vendor and kind, latency and its format;
    a section's heading in small dim capitals; a failed plugin dimmed, with why below."""

    def __init__(self, chooser):
        super().__init__(chooser.list)
        self.c = chooser

    def sizeHint(self, option, index):
        t = self.c.ctx.theme
        e = index.data(ENTRY) or {}
        h = int(t.size("row_h")) if hasattr(t, "size") else 28
        if index.data(HEAD):
            return QtCore.QSize(10, int(h * 0.85))
        return QtCore.QSize(10, h * 2 if e.get("failed") else h)

    def paint(self, p, option, index):
        t = self.c.ctx.theme
        r = option.rect
        p.save()
        head = index.data(HEAD)
        e = index.data(ENTRY) or {}
        pad = int(t.size("space_3"))
        if head:
            f = p.font()
            f.setPointSizeF(f.pointSizeF() * 0.85)
            f.setBold(True)
            p.setFont(f)
            p.setPen(t.color("text_dim"))
            p.drawText(r.adjusted(pad, 0, -pad, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, head.upper())
            p.restore()
            return
        if option.state & QtWidgets.QStyle.StateFlag.State_Selected:
            p.fillRect(r, t.color("highlight"))
        line = QtCore.QRect(r.x(), r.y(), r.width(), int(self.sizeHint(option, index).height() / (2 if e.get("failed") else 1)))
        fm = p.fontMetrics()
        right = line.right() - pad
        # Its format, as a small outlined word.
        badge = e.get("badge", "")
        if badge:
            f = p.font()
            f.setPointSizeF(f.pointSizeF() * 0.8)
            p.setFont(f)
            bw = p.fontMetrics().horizontalAdvance(badge) + 10
            br = QtCore.QRect(right - bw, line.center().y() - 8, bw, 16)
            p.setPen(t.color("line_strong"))
            p.drawRoundedRect(br, 3, 3)
            p.setPen(t.color("text_dim"))
            p.drawText(br, QtCore.Qt.AlignmentFlag.AlignCenter, badge)
            p.setFont(option.font)
            right = br.left() - pad
        for text, width in ((e.get("latency_text", ""), 90), (e.get("kind_text", ""), 110), (e.get("vendor", ""), 130)):
            if text and right - width > line.left() + 160:
                p.setPen(t.color("text_dim"))
                p.drawText(QtCore.QRect(right - width, line.top(), width, line.height()), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, width))
                right -= width + pad
        p.setPen(t.color("text_dim" if e.get("failed") else "text_bright"))
        p.drawText(QtCore.QRect(line.left() + pad, line.top(), max(10, right - line.left() - pad), line.height()),
                   QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, fm.elidedText(e.get("title", ""), QtCore.Qt.TextElideMode.ElideRight, max(10, right - line.left() - pad)))
        if e.get("failed"):
            p.setPen(t.color("warn"))
            below = QtCore.QRect(line.left() + pad * 2, line.bottom(), r.width() - pad * 3, line.height())
            p.drawText(below, QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(TX.tr("Failed its scan: {why}", why=e["failed"]), QtCore.Qt.TextElideMode.ElideRight, below.width()))
        p.restore()


class Chooser(QtWidgets.QFrame):
    """Add insert: one list of chain presets, built-in effects and plugins, searched as
    you type (name, vendor, kind); narrowed by format and by kind. Enter or a click adds
    the one chosen."""

    def __init__(self, ctx, target, bus, replace="", parent=None):
        T = QtCore.Qt.WindowType
        super().__init__(parent, T.Popup | T.FramelessWindowHint)
        self.ctx, self.target, self.bus, self.replace = ctx, target, bus, replace
        self.fmt, self.cat = "all", ""
        self.shown = []
        self.setObjectName("insertChooser")
        t = ctx.theme
        c = lambda n: t.color(n).name()  # noqa: E731
        self.setStyleSheet(f"""
            QFrame#insertChooser {{ background: {c('raised')}; border: 1px solid {c('line_strong')}; border-radius: 8px; }}
            QLineEdit {{ background: {c('sunken')}; color: {c('text_bright')}; border: 1px solid {c('line')}; border-radius: 5px; padding: 5px; }}
            QListWidget {{ background: {c('raised')}; color: {c('text')}; border: none; }}
        """)
        lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_3"))
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(t.size("space_2")))
        self.edit = QtWidgets.QLineEdit(placeholderText=TX.tr("Search effects and plugins"))
        H.tag(self.edit, "audio.add_insert")
        lay.addWidget(self.edit)
        bar = QtWidgets.QHBoxLayout()
        self.formats = CT.Segmented(ctx, [(k, TX.tr(t)) for k, t in FORMATS], "all", on_change=self.set_format)
        self.formats.setToolTip(TX.tr("Built-in effects, or plugins of one format"))
        bar.addWidget(self.formats)
        bar.addStretch(1)
        self.kind_b = CT.Button(ctx, TX.tr("Every kind"), kind="ghost", key=False)
        self.kind_b.setToolTip(TX.tr("Only one kind of effect: EQ and filters, dynamics, reverb…"))
        self.kind_b.clicked.connect(self.kind_menu)
        bar.addWidget(self.kind_b)
        lay.addLayout(bar)
        self.list = QtWidgets.QListWidget()
        self.list.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.list.setItemDelegate(Rows(self))
        self.list.setUniformItemSizes(False)
        lay.addWidget(self.list, 1)
        self.foot = CT.dim(QtWidgets.QLabel())
        lay.addWidget(self.foot)
        self.edit.textChanged.connect(lambda _: self.fill())
        self.edit.returnPressed.connect(self.choose_current)
        self.list.itemClicked.connect(lambda _: self.choose_current())
        self.edit.installEventFilter(self)
        IU._KINDS.clear()
        self.entries = self.read()
        self.fill()

    def read(self):
        """Every entry: chain presets, built-in effects, plugins, and plugins that failed."""
        out = []
        e = self.ctx.engine
        if not self.replace:
            try:
                for p in e.chain_presets():
                    out.append({"group": PRESETS, "title": p["name"], "preset": p["name"], "format": "preset",
                                "kind_text": ", ".join(IU.kind_title(e, i["kind"]) for i in p["inserts"])[:60], "category": ""})
            except Exception:  # noqa: BLE001
                pass
        for k in IU.kinds(e):
            plugin = is_plugin(k["kind"])
            out.append({"group": PLUGINS if plugin else BUILT_IN, "title": k["name"], "kind": k["kind"], "format": k.get("format", "native"),
                        "vendor": k.get("vendor", ""), "category": k.get("category", ""), "kind_text": TX.tr(IU.CATEGORY_TITLES[k["category"]]) if k.get("category") in IU.CATEGORY_TITLES else "",
                        "latency_text": TX.trn("{n} sample", "{n} samples", k["latency"]) if k.get("latency") else "",
                        "badge": FORMAT_NAMES.get(k.get("format", "native"), "").upper() if plugin else TX.tr("built in")})
        try:
            for f in e.plugins(brief=True)["failed"]:
                out.append({"group": PLUGINS, "title": os.path.basename(f["path"]), "format": f["format"], "failed": f["error"], "category": "",
                            "badge": FORMAT_NAMES.get(f["format"], "").upper(), "vendor": ""})
        except Exception:  # noqa: BLE001
            pass
        return out

    def set_format(self, f):
        self.fmt = f
        self.fill()

    def kind_menu(self):
        m = M.Menu(self.ctx, "inserts", TX.tr("Kind of effect"), help="task/plugins", parent=self)
        m.do(TX.tr("Every kind"), lambda: self.set_cat(""), checked=not self.cat)
        for c, title in IU.CATEGORY_TITLES.items():
            m.do(TX.tr(title), lambda c=c: self.set_cat(c), checked=self.cat == c)
        m.exec(self.kind_b.mapToGlobal(QtCore.QPoint(0, self.kind_b.height())))

    def set_cat(self, c):
        self.cat = c
        self.kind_b.setText(TX.tr(IU.CATEGORY_TITLES[c]) if c in IU.CATEGORY_TITLES else TX.tr("Every kind"))
        self.fill()

    def matches(self, x):
        if self.fmt != "all":
            if x["format"] == "preset":
                return False
            if (self.fmt == "native") != (x["format"] == "native") or (self.fmt != "native" and x["format"] != self.fmt):
                return False
        if self.cat and x.get("category") != self.cat:
            return False
        hay = " ".join([x["title"], x.get("vendor", ""), x.get("kind_text", ""), x.get("category", ""), FORMAT_NAMES.get(x["format"], "")]).lower()
        return all(w in hay for w in self.edit.text().lower().split())

    def fill(self):
        self.list.clear()
        self.shown = []
        groups = [PRESETS, BUILT_IN, PLUGINS]
        found = [x for x in self.entries if self.matches(x)]
        for g in groups:
            rows = [x for x in found if x["group"] == g]
            if not rows:
                continue
            h = QtWidgets.QListWidgetItem()
            h.setData(HEAD, TX.tr(g))
            h.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            self.list.addItem(h)
            for x in sorted(rows, key=lambda x: (bool(x.get("failed")), x["title"].lower())):
                it = QtWidgets.QListWidgetItem()
                it.setData(ENTRY, x)
                it.setToolTip(x["failed"] if x.get("failed") else "")
                if x.get("failed"):
                    it.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
                self.list.addItem(it)
                self.shown.append(x)
        effects = [x for x in self.entries if x["format"] != "preset" and not x.get("failed")]
        n = len([x for x in self.shown if x["format"] != "preset" and not x.get("failed")])
        self.foot.setText(TX.tr("{n} of {total} · plugins run in a process of their own", n=n, total=len(effects)))
        self.select(0, 1)

    def selectable(self, row):
        it = self.list.item(row)
        e = it.data(ENTRY) if it else None
        return bool(e) and not e.get("failed")

    def select(self, start, step):
        row = start
        while 0 <= row < self.list.count():
            if self.selectable(row):
                self.list.setCurrentRow(row)
                return
            row += step

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.KeyPress and e.key() in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
            step = 1 if e.key() == QtCore.Qt.Key.Key_Down else -1
            row = self.list.currentRow() + step
            while 0 <= row < self.list.count() and not self.selectable(row):
                row += step
            if 0 <= row < self.list.count():
                self.list.setCurrentRow(row)
            return True
        return False

    def current(self):
        it = self.list.currentItem()
        e = it.data(ENTRY) if it else None
        return e if e and not e.get("failed") else None

    def choose_current(self):
        x = self.current()
        if x is None:
            return
        self.hide()
        try:
            if x.get("preset"):
                self.ctx.run("audio.apply_chain_preset", **{"target": self.target, "bus": self.bus, "name": x["preset"]})
            elif self.replace:
                replace(self.ctx, self.target, self.bus, self.replace, x["kind"])
            else:
                self.ctx.run("audio.add_insert", **{"target": self.target, "bus": self.bus, "kind": x["kind"]})
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Add insert: {problem}", problem=ex))
        self.deleteLater()


def open_chooser(ctx, target, bus, at, replace="", parent=None):
    """The Add insert chooser, below `at` (global)."""
    c = Chooser(ctx, target, bus, replace=replace, parent=parent)
    scr = QtGui.QGuiApplication.screenAt(at) or QtGui.QGuiApplication.primaryScreen()
    g = scr.availableGeometry()
    w, h = 560, 460
    x, y = min(max(g.left(), at.x()), g.right() - w), min(at.y(), g.bottom() - h)
    c.setGeometry(x, y, w, h)
    c.show()
    c.activateWindow()
    c.edit.setFocus()
    return c
