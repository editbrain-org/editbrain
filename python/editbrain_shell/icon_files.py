"""One's own icons, as actions and a window (Settings ▸ Appearance and scale ▸ Icons):
every icon as it is drawn now, whether it is yours or built in, and why one of yours
can't be used; the icons folder opened; the built-in set saved there to copy from; one
of yours taken away, so the built-in one is drawn again. icons.py draws them."""

import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import icons as I
from .actions import action


def _drawings():
    """[(drawing, [action titles using it])], every built-in drawing a button uses."""
    from .actions import ACTIONS
    users = {}
    for name, d in I.ICONS.items():
        users.setdefault(d, []).append(ACTIONS[name].title if name in ACTIONS else name)
    return sorted(users.items())


def _action_of(drawing):
    return next(n for n, d in I.ICONS.items() if d == drawing)


@action("shell.icons", "Icons…")
def window(ctx):
    """The Icons window: every icon as drawn now, yours or built in; open the icons
    folder, save the built-in set to copy from, or go back to the built-in one."""
    IconsWindow(ctx).exec()


@action("shell.icons_folder", "Open the icons folder")
def open_folder(ctx):
    """Open ~/.config/editbrain/icons (made if it isn't there). A file named as an icon is
    ("mark_in.svg" or "mark_in.png") is drawn instead of it; delete it and the built-in
    one is back. Returns the folder."""
    d = I.icons_dir()
    os.makedirs(d, exist_ok=True)
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(d))
    return d


@action("shell.icons_save_builtin", "Save the built-in icons to copy")
def save_builtin(ctx):
    """Write every built-in icon as an SVG into the icons folder's built-in/ (never read
    for icons): copy one up into the icons folder and change it there. Returns the
    folder."""
    out = I.save_builtin(ctx.shell.theme)
    ctx.shell.say(TX.tr("The built-in icons are in {folder}: copy one into {mine} to change it", folder=out, mine=I.icons_dir()))
    return out


# Where each file Use the built-in icon put in the Trash went, newest last.
TRASHED = []


@action("shell.icons_use_builtin", "Use the built-in icon")
def use_builtin(ctx, names=(), ask=True):
    """Go back to the built-in icon for each drawing in `names` ("mark_in"): your file
    for it (and its lit "_on" one) goes to the trash, or into the icons folder's
    removed/ where there is no trash. Asks first unless ask is false. Returns the files
    taken away."""
    files = [p for n in names for k in (n, f"{n}_on") if (p := I.mine().get(k))]
    if not files:
        return []
    if ask and ctx.shell.ask(f"Put {', '.join(os.path.basename(p) for p in files)} in the trash and use the built-in icon?",
                             {"yes": "Use the built-in icon"}) != "yes":
        return []
    for p in files:
        f = QtCore.QFile(p)
        if f.moveToTrash():
            TRASHED.append(f.fileName())  # where it went (the system's Trash)
        else:  # no trash here: kept aside, never deleted
            aside = os.path.join(I.icons_dir(), I.REMOVED)
            os.makedirs(aside, exist_ok=True)
            stem, ext = os.path.splitext(os.path.basename(p))
            to, n = os.path.join(aside, stem + ext), 2
            while os.path.exists(to):
                to, n = os.path.join(aside, f"{stem} {n}{ext}"), n + 1
            os.replace(p, to)
    ctx.shell.icons_changed()
    return files


class IconsWindow(QtWidgets.QDialog):
    def __init__(self, ctx):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx = ctx
        self.setWindowTitle(TX.tr("Icons"))
        self.resize(640, 620)
        lay = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QLabel(
            TX.tr("A file in <b>{folder}</b> named as an icon is (<i>mark_in.svg</i> or <i>mark_in.png</i>) is drawn instead of it, "
                  "everywhere. In an SVG, currentColor is the theme's icon color. Delete your file and the built-in icon is back; "
                  "one that can't be read is drawn built in too.", folder=I.icons_dir()))
        head.setWordWrap(True)
        head.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(head)
        self.find = QtWidgets.QLineEdit(placeholderText=TX.tr("Find an icon"))
        self.find.textChanged.connect(self.fill)
        lay.addWidget(self.find)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels([TX.tr("Icon"), TX.tr("Name"), TX.tr("Yours or built in"), TX.tr("Used by")])
        self.list.setRootIsDecorated(False)
        self.list.setIconSize(QtCore.QSize(24, 24))
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self.chosen)
        lay.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((TX.tr("Open the icons folder"), lambda: open_folder(ctx)), (TX.tr("Save the built-in icons to copy"), lambda: save_builtin(ctx))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        self.back = QtWidgets.QPushButton(TX.tr("Use the built-in icon"))
        self.back.clicked.connect(self.use_builtin)
        row.addWidget(self.back)
        row.addStretch(1)
        close = QtWidgets.QPushButton(TX.tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()
        self.watch = QtCore.QTimer(self, interval=1000)  # the folder's changes, as the shell draws them
        self.watch.timeout.connect(self.refill)
        self.watch.start()
        self.seen = dict(I.mine())

    def refill(self):
        if I.mine() != self.seen:
            self.seen = dict(I.mine())
            self.fill()

    def fill(self):
        word = self.find.text().strip().lower()
        bad = I.check_all(self.ctx.shell.theme)
        self.list.clear()
        for d, users in _drawings():
            if word and word not in d.lower() and not any(word in u.lower() for u in users):
                continue
            own = I.mine().get(d)
            state = (TX.tr("yours can't be read ({problem}): built in", problem=bad[own]) if own in bad else TX.tr("yours: {file}", file=os.path.basename(own))) if own else TX.tr("built in")
            it = QtWidgets.QTreeWidgetItem(["", d, state, ", ".join(users)])
            pm = I.pixmap(_action_of(d), 24, self.ctx.shell.theme, self.devicePixelRatioF())
            if pm is not None:
                it.setIcon(0, QtGui.QIcon(pm))
            it.setData(1, QtCore.Qt.ItemDataRole.UserRole, d)
            self.list.addTopLevelItem(it)
        for i in range(3):
            self.list.resizeColumnToContents(i)
        self.chosen()

    def chosen(self):
        names = [it.data(1, QtCore.Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]
        self.back.setEnabled(any(I.mine().get(n) or I.mine().get(f"{n}_on") for n in names))

    def use_builtin(self):
        names = [it.data(1, QtCore.Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]
        if use_builtin(self.ctx, names):
            self.seen = dict(I.mine())
            self.fill()
