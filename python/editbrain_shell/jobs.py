"""The jobs pop-up (docs/projects-and-media.md, Files coming in): opened from the activity
indicator at the right of the status bar, above it, gone when clicked away from. It lists
the work going on in groups, a group only while something in it runs or failed: ingest (a
row for each file), transcription, faces, proxies, renders and the rest (a line each, as
the indicator's tip says them). Pause, Cancel, Carry on (with files left waiting from
before) and Fast-track: I'm not editing are the engine's commands (PauseIngest,
CancelIngest, Ingest with waiting, FastTrackIngest); Show project media opens the
open project's media as a bin tab. It shows status as it streams and works nothing out."""

import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import actions as AC
from . import activity
from . import controls as C
from . import incoming as IN
from .actions import action

NOT_ENDED = ("queued", "running", "waiting", "full")


@action("ingest.pause", "Pause or resume ingest")
def pause(ctx, paused=None):
    """Pause ingest: the files ingesting finish and no other starts, in any library, until
    resumed (`paused` True or False, else the other way). Proxy making goes on."""
    e = ctx.engine
    now = e.status().ingest_paused if paused is None else not paused
    e.pause_ingest(not now)
    ctx.shell.say(TX.tr("Ingest resumed") if now else TX.tr("Ingest paused: the files ingesting finish, no other starts"))


@action("ingest.cancel", "Cancel ingest")
def cancel(ctx):
    """Cancel every ingest job not finished: those waiting leave the queue, those running
    stop, nothing kept of them (one ingesting again keeps the one there). One file is
    canceled from its row's right-click in its bin."""
    n = ctx.engine.cancel_ingest()
    ctx.shell.say(TX.trn("Canceled {n} ingest job", "Canceled {n} ingest jobs", n) if n else TX.tr("No ingest job to cancel"))


@action("ingest.carry_on", "Carry on ingesting")
def carry_on(ctx):
    """Carry on with the files an ingest left waiting when it stopped part way (editbrain
    or its engine closed): listed as left waiting, they start only when asked."""
    n = ctx.engine.carry_on_ingest()
    ctx.shell.say(TX.trn("Carrying on with {n} file left waiting from before", "Carrying on with {n} files left waiting from before", n) if n else TX.tr("Nothing is waiting from before"))


@action("ingest.fast_track", "Fast-track: I'm not editing")
def fast_track(ctx, on=None):
    """Ingest and transcribe at full speed while you aren't editing: camera files are
    decoded on the graphics card, the transcodes run at normal priority (more at once while
    the processor has cores idle), and transcription, proxies and pictures for the bins
    wait until they are done. Playback and the timeline wait meanwhile, saying why. It goes
    off by itself once the work is done, or when turned off (`on` True or False, else the
    other way)."""
    e = ctx.engine
    want = (not e.status().ingest_fast_track) if on is None else bool(on)
    e.fast_track_ingest(want)


@action("window.jobs", "Jobs")
def show_jobs(ctx):
    """The jobs going on (ingest, transcription, faces, proxies, renders), with Pause,
    Cancel and Fast-track for ingest: the pop-up above the activity indicator."""
    open_popup(ctx.shell)


def open_popup(shell):
    p = getattr(shell, "jobs_popup", None)
    if p is None:
        p = shell.jobs_popup = Popup(shell)
    p.open()


def follow(shell, st):
    """Status as it streams, to the pop-up while it shows."""
    shell.last_status = st
    p = getattr(shell, "jobs_popup", None)
    if p is not None and p.isVisible():
        p.fill()


class Rows(QtWidgets.QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.rows = ctx, []

    def set_rows(self, rows):
        self.rows = rows
        self.setFixedHeight(len(rows) * IN.row_height(self.ctx.theme))
        self.update()

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        IN.paint_rows(p, self.ctx.theme, QtGui.QFontMetrics(self.font()), self.width(), 0, self.rows)


class Popup(QtWidgets.QFrame):
    WIDTH = 380  # px: as wide as the board drew it, narrower than any window

    def __init__(self, shell):
        super().__init__(None, QtCore.Qt.WindowType.Popup)
        self.shell = shell
        self.ctx = AC.Context(shell, None)
        t = shell.theme
        self.setFixedWidth(self.WIDTH)
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Window, t.color("raised"))
        self.setPalette(pal)
        self.setFrameShape(QtWidgets.QFrame.Shape.Box)
        lay = QtWidgets.QVBoxLayout(self)
        m = t.size("space_4")
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(t.size("space_3"))
        top = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(TX.tr("Jobs"))
        C.strong(title)
        top.addWidget(title)
        top.addStretch(1)
        self.media = C.Button(self.ctx, TX.tr("Show project media"), kind="ghost", on_click=self.show_media, key=False)
        C.link(self.media, t)
        top.addWidget(self.media)
        lay.addLayout(top)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(t.size("space_3"))
        lay.addLayout(self.body)
        self.none = QtWidgets.QLabel(TX.tr("Nothing is going on"))
        C.dim(self.none)
        lay.addWidget(self.none)
        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(t.size("space_2"))
        self.pause = C.Button(self.ctx, TX.tr("Pause"), command="ingest.pause", key=False)
        self.cancel = C.Button(self.ctx, TX.tr("Cancel"), kind="danger", command="ingest.cancel", key=False)
        self.carry = C.Button(self.ctx, TX.tr("Carry on"), command="ingest.carry_on", key=False)
        self.fast = C.Toggle(self.ctx, TX.tr("Fast-track: I'm not editing"), False, self.fast_changed)
        foot.addWidget(self.pause)
        foot.addWidget(self.cancel)
        foot.addWidget(self.carry)
        foot.addStretch(1)
        foot.addWidget(self.fast)
        lay.addLayout(foot)
        self.groups = []

    def show_media(self):
        self.hide()
        AC.run(self.ctx, "bin.project_media")

    def fast_changed(self, on):
        # Set by a person: what fill() sets is done with its signals blocked.
        AC.run(self.ctx, {"action": "ingest.fast_track", "args": {"on": bool(on)}})

    def groups_of(self, st):
        """[(title, [IN.Row])] of what is going on, from status and the shell's own work."""
        out = []
        ingest = [j for j in st.ingest if j.state in NOT_ENDED or j.state in IN.DIDNT]
        if ingest:
            out.append((TX.tr("Ingest") + (" · " + TX.tr("paused") if st.ingest_paused else ""),
                        [IN.Row(os.path.basename(j.source), IN.state_words(j), j.progress if j.state in NOT_ENDED else None,
                                bad=j.state in IN.DIDNT, strong=j.served) for j in ingest]))
        _short, tips, _failed = activity.parts_of(st)
        s_short, s_tips, _s_failed = activity.shell_parts(self.shell)
        lines = [t for t in tips + s_tips if not t.startswith(activity.INGEST_MARK)]
        for line in lines:
            head, _, rest = line.partition(": ")
            out.append((head, [IN.Row(rest or head, "")]))
        return out

    def fill(self):
        st = getattr(self.shell, "last_status", None)
        if st is None:
            return
        for w in self.groups:
            w.setParent(None)
            w.deleteLater()
        self.groups = []
        t = self.shell.theme
        groups = self.groups_of(st)
        for title, rows in groups:
            box = QtWidgets.QWidget()
            v = QtWidgets.QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(t.size("space_1"))
            head = QtWidgets.QLabel(title)
            C.heading(head, t)
            v.addWidget(head)
            r = Rows(self.ctx)
            r.set_rows(rows[:8])
            v.addWidget(r)
            if len(rows) > 8:
                more = QtWidgets.QLabel(f"and {len(rows) - 8} more")
                C.dim(more)
                v.addWidget(more)
            self.body.addWidget(box)
            self.groups.append(box)
        self.none.setVisible(not groups)
        self.pause.setText(TX.tr("Resume") if st.ingest_paused else TX.tr("Pause"))
        self.carry.setVisible(any(j.state == "waiting" for j in st.ingest))
        self.fast.blockSignals(True)
        self.fast.setChecked(st.ingest_fast_track)
        self.fast.blockSignals(False)
        self.adjustSize()
        self.place()

    def place(self):
        a = activity.indicator(self.shell)
        if a is not None and a.isVisible():
            at = a.mapToGlobal(QtCore.QPoint(a.width(), 0))
        else:
            w = self.shell.windows[0] if self.shell.windows else None
            at = w.mapToGlobal(QtCore.QPoint(w.width(), w.height())) if w is not None else QtCore.QPoint(self.WIDTH, self.height())
        self.move(at.x() - self.width(), at.y() - self.height() - self.shell.theme.size("space_2"))

    def open(self):
        self.fill()
        self.show()
        self.raise_()
