"""The dial for work going on in the background, at the foot of the tool strip down the
window's left (in the status bar when the strip is hidden): bins read for whole-project
work (the engine's status, `bin_reading`) and proxies being made (`proxy_maker`'s batch).
A ring that fills as it goes, like a browser's download, everything together, each job
and its count in the tip; while the picture moves the work waits, grayed with a pause
mark. Done, it fills, then goes."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX

GONE_MS = 600  # full for this long once done, then gone


class Dial(QtWidgets.QWidget):
    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.done, self.total, self.paused = 0, 0, False
        self.what = ""
        self.label = ""
        self.tail = ""  # the last of the label: how far, or that it is done
        self.setFixedHeight(self.fontMetrics().height() + 4)
        self.gone = QtCore.QTimer(self, singleShot=True, interval=GONE_MS)
        self.gone.timeout.connect(self.hide)
        self.hide()

    def fraction(self):
        return 1.0 if not self.total else min(1.0, self.done / self.total)

    def follow(self, jobs):
        """`jobs`: [(what, done, total, paused)] going on now; none once nothing is."""
        if not jobs:
            if self.isVisible() and not self.gone.isActive():
                self.done, self.paused = self.total, False
                what = "; ".join(TX.tr(w) for w in self.what.split("; "))
                self.setToolTip(TX.tr("{jobs}: done", jobs=what))
                self.tail = TX.tr("done")
                self.label = f"{what}  {self.tail}"
                self.fit()
                self.update()
                self.gone.start()
            return
        self.gone.stop()
        self.what = "; ".join(j[0] for j in jobs)
        n = len(jobs)
        self.done, self.total = sum(j[1] for j in jobs), sum(j[2] for j in jobs)
        self.paused = all(j[3] for j in jobs)
        self.setToolTip("\n".join(TX.tr("{job}: {line} (waiting while it plays)", job=TX.tr(w), line=line) if p else f"{TX.tr(w)}: {line}" for w, line, p in
                                   ((j[0], j[4], j[3]) for j in jobs)))
        pct = f"{int(100 * self.fraction())}%" if self.total else ""
        name = TX.tr(jobs[0][0]) if n == 1 else TX.tr("{count} jobs", count=n)
        self.tail = pct
        self.label = f"{name}  {pct}" + ("  " + TX.tr("(paused while playing)") if self.paused else "")
        self.fit()
        self.show()
        self.update()

    def fit(self):
        h = self.height()
        self.setFixedWidth(h + 10 + self.fontMetrics().horizontalAdvance(self.label) + 8)

    def paintEvent(self, _e):
        t = self.shell.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        d = self.height() - 2
        w = max(2.0, d / 7)
        r = QtCore.QRectF(1 + w / 2, 1 + w / 2, d - w, d - w)
        draw_ring(p, t, r, w, self.fraction(), self.paused)
        p.setPen(t.color("text_dim" if self.paused else "text"))
        p.drawText(QtCore.QRectF(d + 12, 0, self.width() - d - 12, self.height()),
                   int(QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft), self.label)


SHORT = {TX.tr_later("Making proxies"): TX.tr_later("Proxies"), TX.tr_later("Finding every clip"): TX.tr_later("Bins"), TX.tr_later("Moving media"): TX.tr_later("Moving"),
         TX.tr_later("Taking in media"): TX.tr_later("Taking in"), TX.tr_later("Relinking moved media"): TX.tr_later("Relinking")}


class StripDial(Dial):
    """The dial as the tool strip's buttons are: the ring over a word and the percentage."""

    def __init__(self, shell, strip):
        super().__init__(shell)
        self.setFont(strip.font())
        fm = self.fontMetrics()
        self.ring = strip.iconSize().height() + 2
        self.setFixedSize(max(strip.sizeHint().width() - 4, fm.horizontalAdvance(TX.tr("Relinking")) + 8), self.ring + 2 * fm.height() + 8)

    def place(self):
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 4)

    def eventFilter(self, w, e):
        if e.type() == QtCore.QEvent.Type.Resize:
            self.place()
        return False

    def fit(self):
        jobs = [w.strip() for w in self.what.split(";") if w.strip()]
        word = (TX.tr(SHORT[jobs[0]]) if jobs[0] in SHORT else jobs[0].split()[0]) if len(jobs) == 1 else TX.tr("{count} jobs", count=len(jobs))
        tail = TX.tr("paused") if self.paused else self.tail
        self.lines = (word, tail)

    def paintEvent(self, _e):
        t = self.shell.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        d = self.ring
        w = max(2.0, d / 7)
        r = QtCore.QRectF((self.width() - d) / 2 + w / 2, 4 + w / 2, d - w, d - w)
        draw_ring(p, t, r, w, self.fraction(), self.paused)
        p.setPen(t.color("text_dim" if self.paused else "text"))
        fm = self.fontMetrics()
        y = 4 + d + 2
        for line in getattr(self, "lines", ("", "")):
            p.drawText(QtCore.QRectF(0, y, self.width(), fm.height()), int(QtCore.Qt.AlignmentFlag.AlignHCenter), line)
            y += fm.height()


def draw_ring(p, t, r, w, fraction, paused):
    p.setPen(QtGui.QPen(t.color("track_line"), w))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawEllipse(r)
    pen = QtGui.QPen(t.color("text_dim" if paused else "progress"), w)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.drawArc(r, 90 * 16, -int(360 * 16 * fraction))
    if paused:
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_dim"))
        d = r.height()
        bw, bh = d / 7, d / 2.6
        c = r.center()
        for x in (c.x() - bw * 1.5, c.x() + bw * 0.5):
            p.drawRect(QtCore.QRectF(x, c.y() - bh / 2, bw, bh))


def dial(shell):
    """The shell's dial: at the foot of the tool strip, else in the first window's status
    bar; made the first time."""
    win = shell.windows[0]
    strip = getattr(win, "tool_strip", None)
    if strip is not None and strip.isVisible() and not getattr(strip, "compact", False):
        d = getattr(strip, "dial", None)
        if d is None:
            # On the strip, not in its layout: a toolbar's widget shown and hidden by its
            # action relays the strip out each time, and a status every half second kept
            # the shell's whole window busy.
            d = strip.dial = StripDial(shell, strip)
            d.setParent(strip)
            d.hide()
            strip.installEventFilter(d)
            d.place()
        return d
    d = getattr(shell, "_progress_dial", None)
    if d is None:
        d = shell._progress_dial = Dial(shell)
        win.statusBar().addPermanentWidget(d)
    return d


def shown(shell):
    """The dial showing now, if any (the strip's or the status bar's)."""
    strip = getattr(shell.windows[0], "tool_strip", None) if shell.windows else None
    for d in (getattr(strip, "dial", None), getattr(shell, "_progress_dial", None)):
        if d is not None and d.isVisible():
            return d
    return None


def jobs_of(st):
    """What the dial shows from a status: [(what, done, total, paused, its line)]."""
    out = []
    if st.HasField("bin_reading"):
        b = st.bin_reading
        out.append((TX.tr_later("Finding every clip") if not b.what else b.what, b.done, b.total, b.paused, TX.tr("{done} of {total} bins read", done=b.done, total=b.total)))
    m = st.proxy_maker
    if m.queued or m.making:
        clips = len(m.queued)
        if m.batch_total:
            line = TX.trn("{done} of {total} chunks made, {n} clip to go", "{done} of {total} chunks made, {n} clips to go", clips, done=m.batch_done, total=m.batch_total)
        else:
            line = TX.trn("{n} clip queued", "{n} clips queued", clips)
        out.append((TX.tr_later("Making proxies"), m.batch_done, m.batch_total, m.paused, line))
    return out


def follow(shell, st):
    if not shell.windows:  # status still comes for a moment after they are gone
        return
    jobs = jobs_of(st)
    if not jobs:
        d = shown(shell)
        if d is not None:
            d.follow(jobs)
        return
    dial(shell).follow(jobs)
