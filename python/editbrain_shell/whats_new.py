"""Help ▸ What's changed…: what each release brought, and the same shown by itself the
first time a newer editbrain is started on a machine that ran an older one.

The list is here, with the program, so it shows with no network: a release's entry is
written before its tag (docs/releases.md; the release script refuses a release that has
none). Which version this machine last started is kept (SEEN); a machine starting
editbrain for the first time is shown nothing, there being nothing it knew before."""

import html

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import about
from . import controls as C
from . import help as H
from .actions import action

SEEN = "shell.version_seen"  # kept: the version this machine last started
NOTES = "https://github.com/editbrain-org/editbrain/releases/tag/v{}"
START_AFTER_MS = 1200  # after the windows are up
KEPT = 6  # the releases Help ▸ What's changed… goes back

# Newest first: (version, [(what, in a sentence or two)]). Plain words, what a person
# using it would notice; the release's page has the rest.
CHANGES = [
    ("0.1.5", [
        (TX.tr_later("Ganged monitors play exactly in step"),
         TX.tr_later("With the monitors ganged, the second started a frame or two after the first and stayed that far behind. It is brought level with the first as they play.")),
        (TX.tr_later("Many layers play without the odd missed frame"),
         TX.tr_later("A sequence of many picture layers could miss a screen refresh now and then as it played, more often in reverse.")),
        (TX.tr_later("Ready for other languages"),
         TX.tr_later("Everything editbrain says, the engine's messages and the names it gives things included, is in one catalog a translator can work from (text/editbrain.pot). "
         "No translation comes with this release; Settings ▸ General ▸ Language will list each one that does.")),
    ]),
    ("0.1.4", [
        (TX.tr_later("Slates are the project's setting: US, UK or your own pattern"),
         TX.tr_later("Settings ▸ Project ▸ Slates says how take names are read: 36A-2, 2A_4_1 (scene, slate, take, each slate a column on the Page), or a pattern of your own such as S{scene} T{take}. "
         "Settings ▸ General ▸ Slates by default is for projects that have not said. An ending in brackets, as in 2A_4_1 (synced), no longer makes every take a setup of its own.")),
        (TX.tr_later("A take's name against its sound file"),
         TX.tr_later("When takes go onto the Page, those whose sound recorder was told another scene or take are listed, and you choose which the Page goes by: the names or the sound files.")),
        (TX.tr_later("macOS: transcription sets up"),
         TX.tr_later("Set it up in Settings ▸ Media and ingest failed on a Mac, asking for libraries only NVIDIA cards use.")),
        (TX.tr_later("The Markers panel removes several markers at once"),
         TX.tr_later("Shift+click or Ctrl+click chooses rows; Delete removes them all as one undo step.")),
        (TX.tr_later("Settings opens sooner"),
         TX.tr_later("Its first opening took over a second. Save and send on a bug note no longer holds editbrain while the picture is written.")),
    ]),
    ("0.1.3", [
        (TX.tr_later("Windows: an ingest no longer stops with a Unicode error"),
         TX.tr_later("A status line holding a character Windows' own character set lacks ended whatever said it, a dropped file's ingest among them.")),
        (TX.tr_later("The first ingest says what it is asking for"),
         TX.tr_later("On a machine with no media location yet, one box says what the folder is for and offers \"editbrain media\" on the machine's largest drive. Take it, or choose another folder.")),
        (TX.tr_later("Check for updates at start"),
         TX.tr_later("editbrain asks editbrain.org whether a newer version is out as it starts, and says so only when one is. Settings ▸ General ▸ Check for updates at start turns it off.")),
        (TX.tr_later("What's changed"),
         TX.tr_later("This window: shown once after an update, and under Help ▸ What's changed… at any time.")),
        (TX.tr_later("Bug notes say what the machine is"),
         TX.tr_later("A note now holds the computer's model, processor, memory, graphics card and screens, shown to you before it is sent like the rest.")),
        (TX.tr_later("The Assistant's models, newest first"),
         TX.tr_later("Each service's list leaves out dated copies of a model and models that are not for chat.")),
    ]),
    ("0.1.2", [
        (TX.tr_later("The Assistant on more services"),
         TX.tr_later("OpenAI, Gemini and Grok models beside Claude's, each on your own key, and a Local model service for a server of your own.")),
        (TX.tr_later("Premiere-style and Resolve-style keys"),
         TX.tr_later("Edit ▸ Keymap and Settings offer them beside Avid-style. Your keys alone can be exported and imported.")),
        (TX.tr_later("Workspace"),
         TX.tr_later("An interface of its own, with drop buttons while a panel is dragged.")),
        (TX.tr_later("Windows: the Projects and libraries window fills"),
         TX.tr_later("Projects not dated today were missing, and project media showed no rows.")),
    ]),
]


def parts(version):
    return tuple(int(n) for n in version.split("."))


def since(seen, mine=None, changes=None):
    """The releases to show a machine that last started `seen` (None: never said), now
    on `mine`: those after `seen` up to `mine`, newest first; this release's alone when
    it isn't known what was there before."""
    mine = mine or about.VERSION
    upto = [c for c in (CHANGES if changes is None else changes) if parts(c[0]) <= parts(mine)]
    if seen is None:
        return [c for c in upto if parts(c[0]) == parts(mine)]
    try:
        was = parts(seen)
    except ValueError:
        return upto[:1]
    return [c for c in upto if parts(c[0]) > was]


class WhatsNewBox(QtWidgets.QDialog):
    """The releases given, newest first: each change's name and a sentence on it."""

    def __init__(self, shell, releases):
        super().__init__(getattr(shell, "window", None))
        self.shell = shell
        ctx = self.ctx = C.ShellCtx(shell)
        t = ctx.theme
        self.setWindowTitle(TX.tr("What's changed"))
        pad = int(t.size("space_5"))
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(pad, pad, pad, pad)
        v.setSpacing(int(t.size("space_3")))
        name = QtWidgets.QLabel(TX.tr("What's changed in editbrain"))
        name.setFont(t.font("heading"))
        v.addWidget(name)
        inside = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(inside)
        col.setContentsMargins(0, 0, int(t.size("space_3")), 0)
        col.setSpacing(int(t.size("space_2")))
        self.items = []
        for version, changes in releases:
            head = QtWidgets.QLabel(TX.tr("Version {version}", version=version))
            C.heading(head, t)
            col.addWidget(head)
            for what, text in changes:
                title = QtWidgets.QLabel(TX.tr(what))
                title.setWordWrap(True)
                C.strong(title)
                col.addWidget(title)
                body = QtWidgets.QLabel(TX.tr(text))
                body.setWordWrap(True)
                body.setTextFormat(QtCore.Qt.TextFormat.PlainText)
                C.dim(body)
                col.addWidget(body)
                self.items.append((version, what))
        col.addStretch(1)
        self.area = QtWidgets.QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(inside)
        v.addWidget(self.area, 1)
        row = QtWidgets.QHBoxLayout()
        self.url = NOTES.format(releases[0][0]) if releases else ""
        self.page = C.Button(ctx, TX.tr("Its release page"), kind="ghost", on_click=lambda: open_page(self.url), key=False)
        self.page.setToolTip(html.escape(self.url))
        self.page.setVisible(bool(self.url))
        H.tag(self.page, "help.whats_new")
        row.addWidget(self.page)
        row.addStretch(1)
        close = C.Button(ctx, TX.tr("Close"), kind="primary", on_click=self.accept, key=False)
        close.setDefault(True)
        row.addWidget(close)
        v.addLayout(row)
        self.setMinimumWidth(560)
        self.resize(600, 520)


def open_page(url):
    QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))


def show(shell, releases):
    box = WhatsNewBox(shell, releases)
    shell.whats_new = box

    def closed(_result):
        # Qt deletes it at the next turn of the loop, not Python's collector whenever it runs.
        if getattr(shell, "whats_new", None) is box:
            shell.whats_new = None
        box.deleteLater()

    box.finished.connect(closed)
    box.setModal(False)  # not a question: it can stay open beside the work
    box.show()
    box.raise_()
    box.activateWindow()
    return box


@action("help.whats_new", "What's changed…")
def help_whats_new(ctx):
    """What each release of editbrain brought, newest first: every change by name with a
    sentence on it, and a button to the newest release's page. The same window shows by
    itself the first time a newer editbrain is started after an update, with what
    changed since the version that was there before."""
    show(ctx.shell, [c for c in CHANGES if parts(c[0]) <= parts(about.VERSION)][:KEPT])


def at_start(shell, used=None):
    """As editbrain starts: on a machine that last started an older editbrain, what has
    changed since, shown once; the version started is kept. A machine that has never
    said which it started is shown this release's changes if it has been used before
    (`used`: it has a project it opened), nothing if it is new. The window, or None."""
    mine = about.VERSION
    try:
        seen = shell.engine.preferences(SEEN).get(SEEN)
        if seen == mine:
            return None
        if seen is None and used is None:
            used = bool(shell.engine.projects().get("recent"))
        shell.engine.set_preference(SEEN, mine)
    except Exception:  # noqa: BLE001  (the engine gone: nothing to show against)
        return None
    if seen is None and not used:
        return None
    if seen is not None:
        try:
            if parts(seen) > parts(mine):  # an older editbrain started after a newer one
                return None
        except ValueError:
            pass
    releases = since(seen, mine)
    return show(shell, releases) if releases else None
