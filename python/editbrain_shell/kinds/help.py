"""The Help panel: a tab beside Bins. F1 opens it on what you are at (the control under
the pointer if it has help, else the focused panel); Shift+F1 on its contents.

Left, the contents (Getting started, Tasks, Panels, Keys and mouse, Commands) and the
search box over them: typed into, the contents show only the pages holding every word,
those with it in their title first; Enter opens the first. Right, the page: a panel's
page ends with its keys and commands as your keymap has them now. Links go to other
pages; Back and Forward (Alt+← and Alt+→) go through the pages seen. Escape goes back
to where you were: the tab that was in front, and the panel that had the keys."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain.text import tr, trn
from editbrain_shell import help as H
from editbrain_shell import menus as M

PAGE = QtCore.Qt.ItemDataRole.UserRole
KEYMAP = "shell.keymap"


class SearchKeys(QtCore.QObject):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel

    def eventFilter(self, obj, e):
        return e.type() == QtCore.QEvent.Type.KeyPress and self.panel.search_key(e.key())


@registry.panel("help", "Help")
class Help(registry.Panel):
    # Ctrl and + or - size its text, as a terminal's and a browser's do (= is the + key unshifted).
    keys = {"escape": "help.close", "alt+arrowleft": "help.back", "alt+arrowright": "help.forward", "ctrl+f": "help.find",
            "ctrl+=": "shell.text_larger", "ctrl+shift+=": "shell.text_larger", "ctrl+shift++": "shell.text_larger", "ctrl++": "shell.text_larger",
            "ctrl+numplus": "shell.text_larger",
            "ctrl+-": "shell.text_smaller", "ctrl+numminus": "shell.text_smaller", "ctrl+0": "shell.text_normal"}

    def more_menu(self, at):
        """⋯: the panel's menu, as its right-click."""
        self.panel_menu(at)
        return True

    def panel_menu(self, at):
        """The panel's right-click: back and forward, find, the contents, copy."""
        m = M.Menu(self.ctx, "help", tr("Help"), help="panel/help", parent=self.ctx._host)
        m.command("help.back", tr("Back"), why=None if self.past else tr("no page before"))
        m.command("help.forward", tr("Forward"), why=None if self.future else tr("no page after"))
        m.command("help.find", tr("Find…"))
        m.command("help.contents", tr("Contents"))
        m.sep()
        m.do(tr("Copy"), self.view.copy, why=None if self.view.textCursor().hasSelection() else tr("nothing chosen"), key="Ctrl+C")
        m.command("help.close", tr("Back to where you were"))
        m.exec(at)

    def build(self):
        self.shell = self.ctx._shell
        self.all = {}
        self.page = None
        self.past, self.future = [], []
        self.came_from = None  # (panel focused before, the tab that was in front), for Escape
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)

        top = QtWidgets.QHBoxLayout()
        self.back_button = H.tag(QtWidgets.QToolButton(text="◀"), "help.back")
        self.back_button.setToolTip(tr("Back (Alt+←)"))
        self.back_button.clicked.connect(self.back)
        self.forward_button = H.tag(QtWidgets.QToolButton(text="▶"), "help.forward")
        self.forward_button.setToolTip(tr("Forward (Alt+→)"))
        self.forward_button.clicked.connect(self.forward)
        self.search = QtWidgets.QLineEdit(placeholderText=tr("Search help (Ctrl+F)"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        self.search.returnPressed.connect(self.open_first)
        self.search_keys = SearchKeys(self)
        self.search.installEventFilter(self.search_keys)
        for w in (self.back_button, self.forward_button):
            w.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            top.addWidget(w)
        top.addWidget(self.search, 1)
        lay.addLayout(top)

        split = QtWidgets.QHBoxLayout()
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setFixedWidth(220)
        self.tree.itemActivated.connect(lambda it, _c: it.data(0, PAGE) and self.open(it.data(0, PAGE)))
        self.tree.itemClicked.connect(lambda it, _c: it.data(0, PAGE) and self.open(it.data(0, PAGE)))
        split.addWidget(self.tree)
        self.view = QtWidgets.QTextBrowser()
        self.view.setOpenLinks(False)
        # Always there: deciding whether a page needs it lays the page out twice (25 ms
        # for a panel's page, not 9).
        self.view.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.view.anchorClicked.connect(self.link)
        self.docs = {}  # page id: (its text, its document laid out), shown again at once
        self.warm_queue = None
        self.on_theme()
        split.addWidget(self.view, 1)
        lay.addLayout(split, 1)
        self.reload()
        self.open(self.ctx.args.get("page") or "start", remember=False)
        self.view.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda at: self.ctx.panel_menu(self.view.viewport().mapToGlobal(at)))
        root.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        root.customContextMenuRequested.connect(lambda at: self.ctx.panel_menu(root.mapToGlobal(at)))
        return root

    # The pages.

    def reload(self):
        """Read the pages again (a keymap or a panel kind changed)."""
        self.all = H.pages(self.shell)
        self.fill(self.search.text())

    def fill(self, text=""):
        self.tree.clear()
        if text.strip():
            found = H.search(self.all, text)
            head = QtWidgets.QTreeWidgetItem([trn("{n} found", "{n} found", len(found)) if found else tr("Nothing found")])
            head.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(head)
            for pid in found:
                p = self.all[pid]
                it = QtWidgets.QTreeWidgetItem([p.title if p.section in (H.SECTIONS[0], H.SECTIONS[3]) else f"{p.title}  ·  {tr(p.section).lower()}"])
                it.setData(0, PAGE, pid)
                it.setToolTip(0, p.title)
                head.addChild(it)
            head.setExpanded(True)
            return
        groups = {}
        for p in self.all.values():
            if p.section in (H.SECTIONS[0], H.SECTIONS[3]):
                it = QtWidgets.QTreeWidgetItem([p.title])
                it.setData(0, PAGE, p.id)
                self.tree.addTopLevelItem(it)
                continue
            g = groups.get(p.section)
            if g is None:
                g = groups[p.section] = QtWidgets.QTreeWidgetItem([tr(p.section)])
                g.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(g)
                g.setExpanded(p.section != H.SECTIONS[4])  # the commands, many: folded
            it = QtWidgets.QTreeWidgetItem([p.title])
            it.setData(0, PAGE, p.id)
            g.addChild(it)
        # Keys and mouse after the panels, as SECTIONS has it.
        for i in range(self.tree.topLevelItemCount()):
            if self.tree.topLevelItem(i).data(0, PAGE) == "keys":
                it = self.tree.takeTopLevelItem(i)
                at = next((j for j in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(j).text(0) == tr(H.SECTIONS[4])), self.tree.topLevelItemCount())
                self.tree.insertTopLevelItem(at, it)
                break
        self.mark_current()

    def mark_current(self):
        it = self.item_of(self.page)
        if it is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(it)
            self.tree.blockSignals(False)
            self.tree.scrollToItem(it)

    def item_of(self, pid):
        for it in self.tree.findItems("", QtCore.Qt.MatchFlag.MatchContains | QtCore.Qt.MatchFlag.MatchRecursive):
            if it.data(0, PAGE) == pid:
                return it
        return None

    def open(self, pid, remember=True):
        """Show page `pid` (help:<pid> links); an unknown one is an error."""
        if pid not in self.all:
            self.all = H.pages(self.shell)  # a kind or action just added
        if pid not in self.all:
            raise RuntimeError(tr("no help page {page}", page=repr(pid)))
        if remember and self.page is not None and self.page != pid:
            self.past.append(self.page)
            self.future = []
        self.page = pid
        self.show_text(pid)
        self.view.verticalScrollBar().setValue(0)
        if self.warm_queue is None:
            self.warm_queue = self.pages_to_warm()
            QtCore.QTimer.singleShot(50, self.warm)
        self.back_button.setEnabled(bool(self.past))
        self.forward_button.setEnabled(bool(self.future))
        self.mark_current()
        if self.ctx.args.get("page") != pid:
            self.ctx.panel["args"] = {**self.ctx.args, "page": pid}  # kept with the layout when it is next saved

    # A page made once is kept, laid out: a panel's page with its keys and commands is
    # 26 ms to make from its text (the Timeline's, 130 commands) and 5 to show again.

    def document(self, pid):
        """Page `pid`'s document: the one kept if its text is the same (the keymap
        unchanged), else made now."""
        text = self.all[pid].text()
        got = self.docs.get(pid)
        if got is not None and got[0] == text:
            return got[1]
        doc = QtGui.QTextDocument(self.view)  # the view's child: not deleted when another is shown
        doc.setDefaultFont(self.view.font())
        doc.setMarkdown(text)
        doc.setTextWidth(self.view.viewport().width())
        doc.size()  # laid out now, not as it is shown
        if got is not None and got[1] is not self.view.document():
            got[1].deleteLater()
        self.docs[pid] = (text, doc)
        while len(self.docs) > 40:  # the oldest made let go (not the one shown)
            first = next(k for k, v in self.docs.items() if v[1] is not self.view.document())
            self.docs.pop(first)[1].deleteLater()
        return doc

    def show_text(self, pid):
        doc = self.document(pid)
        if doc is not self.view.document():
            self.view.setDocument(doc)

    def pages_to_warm(self):
        """The pages of the panels in the layout, the focused one's first: made ahead
        while nothing plays, so F1 from any of them shows its page at once."""
        sh = self.shell
        focused = (sh.focused_panel() or {}).get("kind") if hasattr(sh, "focused_panel") else None
        kinds = [focused] + [h.panel["kind"] for h in sh.widgets.values()]
        return [pid for pid in dict.fromkeys(f"panel/{k}" for k in kinds if k) if pid in self.all]

    def warm(self):
        """One page made ahead, then the next a moment later; waiting while a monitor plays."""
        try:
            if not self.warm_queue or not self.view.isVisible() and self.view.width() < 50:
                return
            if any(getattr(m, "moving", False) for m in getattr(self.shell, "monitor_states", {}).values()):
                QtCore.QTimer.singleShot(500, self.warm)
                return
            pid = self.warm_queue.pop(0)
            if pid in self.all and pid not in self.docs:
                self.document(pid)
            if self.warm_queue:
                QtCore.QTimer.singleShot(30, self.warm)
        except RuntimeError:  # the panel closed
            pass

    def link(self, url):
        if url.scheme() == "help":
            try:
                self.open(url.path())
            except RuntimeError as e:
                self.ctx.say(str(e))
        elif url.scheme() == "tutorial":
            to = H.tutorial_url(url.path())
            if to is None:
                self.ctx.say(tr("no tutorial {name}", name=repr(url.path())))
            else:
                QtGui.QDesktopServices.openUrl(to)
        else:
            QtGui.QDesktopServices.openUrl(url)

    def open_first(self):
        it = self.tree.topLevelItem(0)
        first = it.child(0) if it is not None and it.childCount() else None
        if first is not None:
            self.open(first.data(0, PAGE))

    def search_key(self, key):
        """A key in the search box: Escape clears it (empty, back from Help), ↓ goes into
        the contents. True if taken."""
        if key == QtCore.Qt.Key.Key_Escape:
            if self.search.text():
                self.search.clear()
            else:
                self.close_help()
            return True
        if key == QtCore.Qt.Key.Key_Down:
            self.tree.setFocus()
            it = self.tree.topLevelItem(0)
            self.tree.setCurrentItem(it.child(0) if it is not None and it.childCount() else it)
            return True
        return False

    def on_theme(self):
        pal = self.view.palette()
        for role in (QtGui.QPalette.ColorRole.Link, QtGui.QPalette.ColorRole.LinkVisited):
            pal.setColor(role, self.ctx.theme.color("link"))
        self.view.setPalette(pal)
        old, self.docs = getattr(self, "docs", {}), {}  # links keep the color they were made with: every page made again
        if self.page is not None:
            self.show_text(self.page)
        for _, doc in old.values():
            doc.deleteLater()

    def on_event(self, event):
        if event.HasField("preference") and event.preference.key == KEYMAP:
            # After the shell has the new keymap: the pages show it.
            QtCore.QTimer.singleShot(0, self.refresh_keys)

    def refresh_keys(self):
        self.reload()
        if self.page is not None:
            at = self.view.verticalScrollBar().value()
            self.show_text(self.page)
            self.view.verticalScrollBar().setValue(at)

    def state(self):
        return {"page": self.page, "past": self.past, "future": self.future, "search": self.search.text()}

    def restore(self, s):
        self.past, self.future = list(s.get("past") or []), list(s.get("future") or [])
        self.search.setText(s.get("search") or "")
        if s.get("page"):
            self.open(s["page"], remember=False)

    # Its actions.

    @registry.panel_action("help.back", "Back to the help page before")
    def back(self):
        """Back to the page seen before this one in Help."""
        if self.past:
            self.future.append(self.page)
            self.open(self.past.pop(), remember=False)

    @registry.panel_action("help.forward", "Forward to the help page after")
    def forward(self):
        """Forward again to the page gone back from."""
        if self.future:
            self.past.append(self.page)
            self.open(self.future.pop(), remember=False)

    @registry.panel_action("help.find", "Search help")
    def find(self, clear=False):
        """Type into the search box: the contents then show only the pages holding every
        word typed; Enter opens the first, ↓ goes into them."""
        if clear:
            self.search.clear()
        self.search.setFocus(QtCore.Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    @registry.panel_action("help.close", "Back from Help to where you were")
    def close_help(self):
        """Back to where you were before Help: the tab that was in front of it comes
        forward again, and the panel that had the keys has them again."""
        before, behind = self.came_from or (None, None)
        sh = self.shell
        if behind is not None and behind in sh.widgets:
            g = sh.group_of(behind)
            if g is not None:
                g.setCurrentWidget(sh.widgets[behind])
        elif "bins" in sh.widgets and sh.group_of("bins") is sh.group_of(H.PANEL):
            sh.group_of("bins").setCurrentWidget(sh.widgets["bins"])
        if before is not None and before in sh.widgets:
            sh.show_panel(before)
        elif "timeline" in sh.widgets:
            sh.go_to_kind("timeline")
