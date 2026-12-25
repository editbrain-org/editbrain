"""The render cache in the shell (timeline renders, step 4): its page
(Settings ▸ Render cache ▸ Show the cache…, the ruler's right-click), the question
before a big clean-up, and keeping a sequence's renders.

The page lists each sequence's claim on the renders its cut uses (its project, the
sequence, who opened it and when), how much is claimed and how much recent (undo
history, a just-changed cut), with a Delete for each; then what nothing claims, and
Delete unused renders (by the rules) or Delete everything unclaimed and recent. The
rules are settings (Settings ▸ Render cache). A clean-up bigger than the asking size
waits for a yes: the engine says so in status (renders_ask) and a question comes up
here: Not now, Show the cache, or Delete."""

import time

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from .actions import action


def gb(b):
    return f"{b / 1e9:.1f} GB" if b >= 1e8 else f"{b / 1e6:.0f} MB"


def summary(ctx):
    """One line: the cache's size, the cap, the drive's free space."""
    try:
        c = ctx.engine.render_cache()
    except Exception:  # noqa: BLE001
        return TX.tr("No project open")
    if not c.get("dirs"):
        return TX.tr("No render cache: the project has no library")
    free = c["drive_free"] / c["drive_size"] * 100 if c.get("drive_size") else 0
    cap = c["cap"] if c["cap"] < 2**62 else 0
    return (TX.tr("{used} of {cap} (the cap)", used=gb(c["used"]), cap=gb(cap)) + (" · " if cap else "") + TX.tr("drive {free}% free", free=f"{free:.0f}")
            + (" · " + TX.tr("rendering stopped: the drive is too full") if c.get("low_space") else ""))


class CacheWindow(QtWidgets.QDialog):
    """The render cache: each sequence's claim, what nothing claims, Delete."""

    def __init__(self, shell):
        super().__init__(shell.window if hasattr(shell, "window") else None)
        self.shell = shell
        self.setWindowTitle(TX.tr("Render cache"))
        self.resize(820, 460)
        v = QtWidgets.QVBoxLayout(self)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        self.table = QtWidgets.QTreeWidget()
        self.table.setHeaderLabels(["Project · sequence", TX.tr("Claimed"), TX.tr("Recent"), TX.tr("Opened"), ""])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        v.addWidget(self.table, 1)
        self.foot = QtWidgets.QLabel()
        self.foot.setWordWrap(True)
        v.addWidget(self.foot)
        row = QtWidgets.QHBoxLayout()
        self.unused = QtWidgets.QPushButton(TX.tr("Delete unused renders"))
        self.unused.clicked.connect(lambda: self.delete(recent=False))
        self.all = QtWidgets.QPushButton(TX.tr("Delete everything unclaimed and recent"))
        self.all.clicked.connect(lambda: self.delete(recent=True))
        row.addWidget(self.unused)
        row.addWidget(self.all)
        row.addStretch(1)
        close = QtWidgets.QPushButton(TX.tr("Close"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        v.addLayout(row)
        self.fill()

    def fill(self):
        e = self.shell.engine
        try:
            c = e.render_cache()
        except Exception as ex:  # noqa: BLE001
            self.head.setText(TX.tr("Render cache: {problem}", problem=ex))
            return
        self.cache = c
        dirs = c.get("dirs") or []
        self.head.setText(f"<b>{summary_from(c)}</b><br>{'<br>'.join(dirs[:3]) or 'No render cache: the project has no library to keep renders in'}")
        self.table.clear()
        rows = sorted(c.get("rows") or [], key=lambda r: (not r["this_project"], r["project"], r["name"]))
        for r in rows:
            project = r["project"].rsplit("/", 1)[-1].removesuffix(".ebp")
            name = f"{project} · {r['name'] or TX.tr('sequence {number}', number=r['sequence'])}" + (" 📌" if r["kept"] else "")
            days = (time.time() - r["opened"]) / 86400
            when = TX.tr("today") if days < 1 else TX.tr("yesterday") if days < 2 else TX.tr("{days} days ago", days=f"{days:.0f}")
            who = TX.tr("you") if r["mine"] else r["editor"] or r["machine"]
            opened = f"{when} · {who}" + (" · " + TX.tr("lapsed") if r["lapsed"] else " · " + TX.tr("kept") if r["kept"] and days > c["rules"]["lapse_days"] else "")
            it = QtWidgets.QTreeWidgetItem([name, gb(r["claimed"]) if r["claimed"] else "—", gb(r["recent"]) if r["recent"] else "—", opened, ""])
            self.table.addTopLevelItem(it)
            b = QtWidgets.QPushButton(TX.tr("Delete"))
            b.setToolTip(TX.tr("Delete this sequence's renders (they play live again, and can be rendered again)"))
            b.clicked.connect(lambda _=False, claim=r["claim"]: self.delete(claim=claim))
            self.table.setItemWidget(it, 4, b)
        for col in range(4):
            self.table.resizeColumnToContents(col)
        rules = c.get("rules") or {}
        self.foot.setText(TX.tr("Not claimed by any cut: {unclaimed} (deleted at the next clean-up). Recent: {recent} (kept {recent_days} days). "
                                "A cut not opened for {lapse_days} days lets go of its renders unless kept. Rules: Settings ▸ Render cache.",
                                unclaimed=gb(c["unclaimed"]), recent=gb(c["recent"]), recent_days=f"{rules.get('recent_days', 14):g}", lapse_days=f"{rules.get('lapse_days', 30):g}"))
        self.unused.setText(TX.tr("Delete unused renders ({size})", size=gb(c["unclaimed"])))

    def delete(self, recent=False, claim=""):
        e = self.shell.engine
        try:
            got = e.delete_unused_renders(recent=recent, claim=claim)
            if got.get("asked"):
                if not ask(self.shell, got["would"], got.get("lines") or [], parent=self):
                    return
                got = e.delete_unused_renders(recent=recent, claim=claim, confirm=True)
        except Exception as ex:  # noqa: BLE001
            self.shell.say(TX.tr("Render cache: {problem}", problem=ex))
            return
        self.shell.say(TX.trn("Deleted {n} render ({size})", "Deleted {n} renders ({size})", got.get("deleted", 0), size=gb(got.get("bytes", 0))))
        self.fill()


def summary_from(c):
    free = c["drive_free"] / c["drive_size"] * 100 if c.get("drive_size") else 0
    cap = c["cap"] if c["cap"] < 2**62 else 0
    return (TX.tr("{used} of {cap} (the cap: {percent}% of the drive)", used=gb(c["used"]), cap=gb(cap), percent=f"{c['rules']['cap_pct']:g}")
            + " · " + TX.tr("drive {free}% free", free=f"{free:.0f}"))


def ask(shell, would, lines, parent=None):
    """The question before a big clean-up: True to delete."""
    box = QtWidgets.QMessageBox(parent or getattr(shell, "window", None))
    box.setWindowTitle(TX.tr("Render cache"))
    box.setText(TX.tr("Delete {size} of renders?", size=gb(would)))
    box.setInformativeText(TX.tr("The cache is over its cap, or these are unused. No open cut uses them, and they can be rendered again.") + "\n\n" + "\n".join(lines[:8]))
    delete = box.addButton(TX.tr("Delete {size}", size=gb(would)), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    show = box.addButton(TX.tr("Show the cache"), QtWidgets.QMessageBox.ButtonRole.ActionRole)
    box.addButton(TX.tr("Not now"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is show:
        open_window(shell)
        return False
    return box.clickedButton() is delete


def open_window(shell):
    w = getattr(shell, "renders_cache_window", None)
    if w is None:
        w = shell.renders_cache_window = CacheWindow(shell)
    else:
        w.fill()
    w.show()
    w.raise_()
    return w


_asked = {}


def follow(shell, st):
    """Status: a clean-up waiting for a yes asks, once for each."""
    said = st.renders_ask
    if not said or _asked.get(id(shell)) == said:
        if not said:
            _asked.pop(id(shell), None)
        return
    _asked[id(shell)] = said
    size, _, lines = said.partition("|")

    def put():
        try:
            c = shell.engine.render_cache()
            would = (c.get("ask") or {}).get("bytes", 0)
        except Exception:  # noqa: BLE001
            return
        if would and ask(shell, would, lines.split("\n")):
            try:
                got = shell.engine.delete_unused_renders(confirm=True)
                shell.say(TX.tr("Deleted {count} renders ({size})", count=got.get("deleted", 0), size=gb(got.get("bytes", 0))))
            except Exception as ex:  # noqa: BLE001
                shell.say(TX.tr("Render cache: {problem}", problem=ex))
    # After the event: a question is never put from inside the state stream's handling.
    QtCore.QTimer.singleShot(0, put)
    _ = size


@action("renders.cache", "Show the render cache")
def show_cache(ctx):
    """The render cache: what each sequence's cut claims, what is recent and what nothing
    claims, with Delete for each (Settings ▸ Render cache has its rules)."""
    open_window(ctx.shell)


@action("renders.delete_unused", "Delete unused renders")
def delete_unused(ctx, recent=False):
    """Clean up the render cache by its rules: renders no cut claims, then recent ones
    while it is over its cap (with `recent`, every unclaimed and recent one). A big
    clean-up asks first."""
    e = ctx.engine
    got = e.delete_unused_renders(recent=recent)
    if got.get("asked"):
        if not ask(ctx.shell, got["would"], got.get("lines") or []):
            return got
        got = e.delete_unused_renders(recent=recent, confirm=True)
    ctx.shell.say(TX.trn("Deleted {n} unused render ({size})", "Deleted {n} unused renders ({size})", got.get("deleted", 0), size=gb(got.get("bytes", 0))))
    return got
