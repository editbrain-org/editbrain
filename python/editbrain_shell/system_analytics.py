"""System analytics in the shell (Settings ▸ System analytics):
Measure this machine, and the results page.

The engine measures where this machine's limits are on the open project's footage:
each kind of picture decoded on every decode thread at once, the GPU compositing layers
plain and with a blur, media locations' read speeds. It runs in the engine's own thread
(status analytics says its progress); the page shows the progress, Stop, and then the
results in plain words: about how many layers of each kind play live, from a fast drive
and from each media location, and what the GPU composites. The render bar's yellow and
red follow the results, refined whenever playback drops frames."""

import time

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from .actions import action



def _day(t):
    """"Nov 9, 2026": the day without a leading zero, on every system (strftime's %-d is
    Linux's only; Windows refuses it)."""
    return f"{time.strftime('%b', t)} {t.tm_mday}, {t.tm_year}"

def summary(ctx):
    """One line: when measured and the first result, or that it has not been."""
    try:
        a = ctx.engine.analytics()
    except Exception:  # noqa: BLE001
        return TX.tr("Not measured")
    if a.get("measuring"):
        return TX.tr("Measuring: {what}", what=a["measuring"])
    r = a.get("results")
    if a.get("other_machine"):
        return TX.tr("Measured on another machine ({other_machine}): measure this one", other_machine=a['other_machine'])
    if not r:
        return (TX.tr("Not measured yet: the render bar uses rough figures (the last try: {problem})", problem=a["failed"]) if a.get("failed")
                else TX.tr("Not measured yet: the render bar uses rough figures"))
    when = _day(time.localtime(r.get("at", 0)))
    first = (a.get("lines") or [""])[0]
    return TX.tr("Measured {when}", when=when) + (f" · {first}" if first else "")


class AnalyticsWindow(QtWidgets.QDialog):
    """The results, the measurement's progress, Measure this machine and Stop."""

    def __init__(self, shell):
        super().__init__(shell.window if hasattr(shell, "window") else None)
        self.shell = shell
        self.setWindowTitle(TX.tr("System analytics"))
        self.resize(720, 400)
        v = QtWidgets.QVBoxLayout(self)
        from . import controls as C
        # Results (or the engine's own speeds) from another machine or card: said so, until
        # this one is measured (a new machine otherwise runs on the old one's).
        self.elsewhere = C.Banner(C.ShellCtx(shell), TX.tr("Measured on another machine"), "", tone="warn")
        self.elsewhere.hide()
        v.addWidget(self.elsewhere)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        self.body = QtWidgets.QLabel()
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        v.addWidget(self.body, 1)
        self.foot = QtWidgets.QLabel(TX.tr("Measured on the open project's footage, with every decode thread busy. "
                                     "The render bar's yellow and red follow these, refined whenever playback drops frames."))
        self.foot.setWordWrap(True)
        v.addWidget(self.foot)
        row = QtWidgets.QHBoxLayout()
        self.measure = QtWidgets.QPushButton(TX.tr("Measure this machine"))
        self.measure.clicked.connect(self.start)
        self.stop = QtWidgets.QPushButton(TX.tr("Stop"))
        self.stop.clicked.connect(self.halt)
        row.addWidget(self.measure)
        row.addWidget(self.stop)
        row.addStretch(1)
        close = QtWidgets.QPushButton(TX.tr("Close"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        v.addLayout(row)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.fill)
        self.fill()

    def start(self):
        try:
            got = self.shell.engine.measure_machine()
            self.shell.say(TX.trn("Measuring this machine on {n} kind of picture", "Measuring this machine on {n} kinds of picture", got.get("kinds", 0)))
        except Exception as ex:  # noqa: BLE001
            self.head.setText(f"<b>Can't measure:</b> {ex}")
            return
        self.fill()

    def halt(self):
        try:
            self.shell.engine.measure_machine(stop=True)
        except Exception:  # noqa: BLE001
            pass

    def fill(self):
        try:
            a = self.shell.engine.analytics()
        except Exception as ex:  # noqa: BLE001
            self.head.setText(TX.tr("System analytics: {problem}", problem=ex))
            return
        measuring = a.get("measuring") or ""
        self.measure.setEnabled(not measuring)
        self.stop.setVisible(bool(measuring))
        if measuring:
            self.timer.start()
        else:
            self.timer.stop()
        r = a.get("results")
        other = a.get("other_machine") or ""
        self.elsewhere.setVisible(bool(other) and not measuring)
        if other:
            self.elsewhere.set_text(TX.tr("Measured on another machine"),
                                    TX.tr("{other}. This one is {this}: Measure this machine to measure it.", other=other, this=a.get("this_machine", TX.tr("different"))))
        if measuring:
            self.head.setText(TX.tr("<b>Measuring this machine:</b> {what}…", what=measuring))
        elif r:
            when = _day(time.localtime(r.get("at", 0))) + time.strftime(" at %H:%M", time.localtime(r.get("at", 0)))
            mem = r.get("gpu_memory") or 0
            gpu = TX.tr("{name} ({gb} GB of video memory)", name=r.get("gpu_name", ""), gb=f"{mem / 2 ** 30:.0f}") if mem else r.get("gpu_name", "")
            self.head.setText(TX.tr("<b>Measured {when}</b>", when=when) + " · " + TX.trn("{n} decode thread", "{n} decode threads", r.get("threads", 0)) + f" · {gpu}")
        else:
            self.head.setText("<b>Not measured yet.</b> The render bar uses rough figures until it is."
                              + (f"<br>The last try: {a['failed']}" if a.get("failed") else ""))
        lines = a.get("lines") or []
        self.body.setText("<br>".join(f"• {ln}" for ln in lines) if lines else "")


def open_window(shell):
    w = getattr(shell, "analytics_window", None)
    if w is None:
        w = shell.analytics_window = AnalyticsWindow(shell)
    else:
        w.fill()
    w.show()
    w.raise_()
    return w


_was = {}


def follow(shell, st):
    """Status: a measurement finishing says so."""
    now = st.analytics
    before = _was.get(id(shell), "")
    _was[id(shell)] = now
    if before and not now:
        def done():
            try:
                a = shell.engine.analytics()
            except Exception:  # noqa: BLE001
                return
            if a.get("failed"):
                shell.say(TX.tr("System analytics: {failed}", failed=a['failed']))
            else:
                shell.say(TX.tr("System analytics: measured (Settings ▸ System analytics)"))
            w = getattr(shell, "analytics_window", None)
            if w is not None:
                w.fill()
        QtCore.QTimer.singleShot(0, done)


@action("analytics.measure", "Measure this machine")
def measure(ctx):
    """System analytics: where this machine's limits are, measured on the open project's
    footage (about half a minute); the results page shows its progress."""
    w = open_window(ctx.shell)
    w.start()


@action("analytics.show", "Show the system analytics")
def show(ctx):
    """System analytics' results: how many layers of each kind of picture play live, from
    each media location, and what the GPU composites."""
    open_window(ctx.shell)
