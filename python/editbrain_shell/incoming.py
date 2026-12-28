"""Files coming into a bin (docs/projects-and-media.md, Files coming in): a strip at the
bin's foot, a row for each ingest job the engine says is for this bin (status
IngestJob.bin), with how far it has got and its state. It shows status and works nothing
out: which bin a job is for is the engine's to say. A row's right-click has Cancel, Try
again and Remove, each one engine command (the bin's actions)."""

import os

from PySide6 import QtCore, QtGui, QtWidgets
from editbrain import text as TX

DIDNT = ("failed", "rejected")  # a file that didn't come in
ENDED = (*DIDNT, "cancelled")  # shown until removed or tried again
MOST = 5  # rows shown; the rest said in one line under them


def state_words(j):
    """What a job's row says at its right."""
    pct = int(round(j.progress * 100))
    if j.state in DIDNT:
        return TX.tr("didn't come in")
    if j.state == "cancelled":
        return TX.tr("canceled")
    if j.served:
        return TX.tr("cut at once · copying {pct}%", pct=pct) if j.state == "running" else TX.tr("cut at once · copy waiting")
    if j.state == "running":
        return TX.tr("coming in {pct}%", pct=pct)
    if j.state == "waiting":
        return TX.tr("left waiting")
    if j.state == "full":
        return TX.tr("no room on its drive")
    return "waiting"


class Row:
    """A row of work going on: its name, its state at the right, how far it has got (0 to
    1; None: no bar), `bad` (didn't go: in the warning color), `strong` (in the text's own
    color, not dimmed: a clip already in use)."""

    def __init__(self, name, state, progress=None, bad=False, strong=False):
        self.name, self.state, self.progress, self.bad, self.strong = name, state, progress, bad, strong


def row_height(t):
    return t.size("row_h") + t.size("space_2")


def paint_rows(p, t, fm, w, top, rows, chip=False):
    """`rows` painted from `top` down, each row_height tall, banded: the name (after a
    dashed chip, with `chip`: a clip still to come), its state at the right, a bar under the
    name for how far it has got. Shared by a bin's files coming in and the jobs pop-up."""
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    h = row_height(t)
    pad, side = t.size("space_3"), t.size("space_3") + t.size("space_1")
    for n, r in enumerate(rows):
        y = top + n * h
        if n % 2:
            p.fillRect(QtCore.QRect(0, y, w, h), t.color("raised"))
        x0 = pad
        if chip:
            mid = y + (h - t.size("space_2")) // 2
            p.setPen(QtGui.QPen(t.color("warn" if r.bad else "info"), 1, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QtCore.QRectF(pad, mid - side / 2, side, side), t.size("radius_s") - 1, t.size("radius_s") - 1)
            x0 = pad + side + t.size("space_3")
        sw = fm.horizontalAdvance(r.state)
        name_w = max(0, w - x0 - sw - 2 * pad)
        text_h = h - (t.size("space_2") if r.progress is not None else 0)
        p.setPen(t.color("warn") if r.bad else t.color("text" if r.strong else "text_dim"))
        p.drawText(QtCore.QRect(x0, y, name_w, text_h), int(QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft),
                   fm.elidedText(r.name, QtCore.Qt.TextElideMode.ElideMiddle, name_w))
        p.setPen(t.color("warn") if r.bad else t.color("text_dim"))
        p.drawText(QtCore.QRect(w - pad - sw, y, sw, text_h), int(QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignRight), r.state)
        if r.progress is not None:  # how far it has got, under its name
            bar = QtCore.QRectF(x0, y + h - t.size("space_2") - 1, name_w, 3)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("sunken"))
            p.drawRoundedRect(bar, 1.5, 1.5)
            if not r.bad and r.progress > 0:
                p.setBrush(t.color("progress"))
                p.drawRoundedRect(QtCore.QRectF(bar.x(), bar.y(), bar.width() * min(1.0, r.progress), bar.height()), 1.5, 1.5)
    p.restore()


class Incoming(QtWidgets.QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.jobs, self.key = [], None
        self.setMouseTracking(True)
        self.hide()

    @property
    def t(self):
        return self.panel.ctx.theme

    def follow(self, st):
        """The jobs status says are for this bin, shown if they changed."""
        b = self.panel.bin
        jobs = [j for j in st.ingest if b and j.bin == b]
        key = [(j.library, j.job, j.state, round(j.progress, 2), j.served, j.note) for j in jobs]
        if key == self.key:
            return
        self.key, self.jobs = key, jobs
        lines = min(len(jobs), MOST) + (1 if len(jobs) > MOST else 0)
        self.setFixedHeight(lines * self.row_h() + (1 if jobs else 0))
        self.setVisible(bool(jobs))
        self.update()

    def row_h(self):
        return row_height(self.t)

    def job_at(self, pos):
        n = int((pos.y() - 1) // self.row_h())
        return self.jobs[n] if 0 <= n < min(len(self.jobs), MOST) else None

    def paintEvent(self, _e):
        t = self.t
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("surface"))
        p.setPen(t.color("line"))
        p.drawLine(0, 0, self.width(), 0)
        rows = [Row(os.path.basename(j.source), state_words(j), j.progress, bad=j.state in ENDED, strong=j.served) for j in self.jobs[:MOST]]
        paint_rows(p, t, QtGui.QFontMetrics(self.font()), self.width(), 1, rows, chip=True)
        more = len(self.jobs) - MOST
        if more > 0:
            p.setPen(t.color("text_dim"))
            pad, h = t.size("space_3"), row_height(t)
            p.drawText(QtCore.QRect(pad, 1 + MOST * h, self.width() - 2 * pad, h), int(QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft),
                       TX.tr("and {more} more coming in", more=more))

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:
            j = self.job_at(e.pos())
            if j is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), "\n".join(x for x in (j.source, j.note) if x), self)
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().event(e)

    def contextMenuEvent(self, e):
        from editbrain_shell import menus
        j = self.job_at(e.pos())
        if j is None:
            self.panel.ctx.panel_menu(e.globalPos())
            return
        m = menus.Menu(self.panel.ctx, "bin.incoming", os.path.basename(j.source), help="panel/bin", own=True)
        at = {"library": j.library, "job": j.job}
        if j.state not in ENDED and j.state != "done":
            m.command("bin.cancel_incoming", **at)
        if j.state in ENDED:
            m.command("bin.retry_incoming", why=TX.tr("it isn't media editbrain can read") if j.state == "rejected" else None, **at)
            m.command("bin.remove_incoming", **at)
        m.exec(e.globalPos())
