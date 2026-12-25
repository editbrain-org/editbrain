"""Full-screen playback: the active monitor's picture alone on the whole screen, black
around it at its own aspect (the engine fits it), under it the timecode and how it
plays (▶ 1×), each if asked for.

The picture moves into a window of its own and the monitor's panel lets go of it
without being hidden or resized (both are slow with a live picture: see the shell's
speed traps), so playing carries on across the switch. Every key works as it does in
the main window (the shell takes keys for the whole application); Esc or Ctrl+` comes
back.

It plays on the screen chosen (Settings ▸ Playback ▸ Full-screen playback on, or its
own right-click), so the picture can play on one screen
while editing goes on on the other; by default the screen
editbrain's window is on. A chosen screen not plugged in: editbrain's own, said so.
"""

from fractions import Fraction

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain.qt import Monitor as Picture
from editbrain import text as TX

from . import actions as A
from .actions import action

TIMECODE = "shell.screening_timecode"  # preference: the timecode shown under the picture (true unless false)
SCREEN = "shell.screening_screen"  # preference: the screen it plays on, by name; "" the one editbrain's window is on
PLAY_STATE = "shell.screening_play_state"  # preference: how it plays shown beside the timecode, "▶ 1×" (true unless false)


def play_state(speed):
    """How a monitor plays, as full-screen playback shows it: "▶ 1×", "◀ 2×", "▶ 0.5×",
    "❚❚" still."""
    f = Fraction(*speed)
    if f == 0:
        return "❚❚"
    n = abs(f)
    x = str(n.numerator) if n.denominator == 1 else f"{float(n):.3g}"
    return f"{'▶' if f > 0 else '◀'} {x}×"


class Screening(QtWidgets.QWidget):
    def __init__(self, shell, which):
        super().__init__(None, QtCore.Qt.WindowType.Window | QtCore.Qt.WindowType.FramelessWindowHint)
        self.shell, self.which = shell, which
        self.setWindowTitle(TX.tr("editbrain: full-screen playback"))
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("black"))
        self.setPalette(pal)
        self.setAutoFillBackground(True)
        self.picture = Picture()
        self.picture.said.connect(lambda text: self.shell.say(TX.tr("full-screen playback: {text_}", text_=text)))
        self.picture.installEventFilter(self)
        # The timecode's strip keeps its height shown or not: the picture is never
        # resized by turning it on or off.
        self.readout = QtWidgets.QLabel(alignment=QtCore.Qt.AlignmentFlag.AlignCenter)
        font = shell.theme.font("mono")
        font.setPointSizeF(font.pointSizeF() * 2.5)  # read from across the room
        self.readout.setFont(font)
        self.readout.setStyleSheet(f"color: {shell.theme.color('text').name()}; background: black;")  # data colour: the screen round the picture is black
        self.readout.setFixedHeight(QtGui.QFontMetrics(self.readout.font()).height() * 2)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.picture, 1)
        lay.addWidget(self.readout)
        self.showing = checked(shell)
        self.state_shown = checked(shell, PLAY_STATE)
        self.update_readout()
        self.ticker = QtCore.QTimer(self, interval=40, timeout=self.update_readout)  # the playhead's timecode, following it
        self.ticker.start()

    def open(self):
        from . import hyprland as _hyprland
        screen, missing = chosen_screen(self.shell)
        if missing:
            self.shell.say(TX.tr("{missing} isn't plugged in: full-screen playback on editbrain's own screen", missing=missing))
        self.screen_name = screen.name()
        own = self.shell.windows[0].screen() if self.shell.windows else None
        self.setGeometry(screen.geometry())
        if _hyprland.active():
            # Hyprland puts a new window on the workspace in front: moved to the screen's.
            before = set(_hyprland.ours())
            self.show()
            _hyprland.to_screen(self, screen.name(), before, self.showFullScreen)
        else:
            self.showFullScreen()
        if own is None or own is screen:
            self.activateWindow()  # on another screen, the editing window keeps the keys' focus
        QtCore.QTimer.singleShot(0, self._take)

    def _take(self):
        body = self.body()
        if body is not None:
            body.picture.detach(window_stays=True)  # the panel stays as it is, its picture let go
        try:
            self.picture.attach(self.shell.engine, self.which)
        except Exception as e:  # noqa: BLE001
            self.shell.say(TX.tr("full-screen playback: {problem}", problem=e))

    def body(self):
        h = self.shell.widgets.get(self.which)
        inst = getattr(h, "instance", None)
        return getattr(inst, "body", None)

    def leave(self):
        """Back to the monitor's panel, the picture going back there."""
        self.picture.detach()
        self.hide()
        body = self.body()
        if body is not None:
            body._attach()
        self.deleteLater()

    def show_timecode(self, on):
        self.showing = on
        self.update_readout()

    def show_play_state(self, on):
        self.state_shown = on
        self.update_readout()

    def update_readout(self):
        st = self.shell.monitor_states.get(self.which)
        parts = []
        if st is not None and st.frame is not None:
            if self.showing:
                parts.append(st.timecode(st.frame))
            if self.state_shown:
                parts.append(play_state(st.speed))
        text = "    ".join(parts)
        if text != self.readout.text():
            self.readout.setText(text)

    def menu(self, at):
        from . import menus as M
        m = M.Menu(A.Context(self.shell, self.shell.focused_panel()), "screening", TX.tr("Full-screen playback"), help="task/playing-and-marking", parent=self)
        m.command("editbrain.play_stop")
        m.command("editbrain.go_to_in", TX.tr("Go to the in"))
        m.command("editbrain.go_to_out", TX.tr("Go to the out"))
        m.command("editbrain.match_frame")
        m.sep()
        on = m.sub(TX.tr("Play on"))
        for name, label in screen_choices():
            on.command("shell.screening_screen", label, checked=(self.shell.engine.preferences(SCREEN).get(SCREEN) or "") == name, name=name)
        m.sep()
        m.command("shell.screening_timecode", TX.tr("Show timecode"), checked=self.showing)
        m.command("shell.screening_play_state", TX.tr("Show how it plays (▶ 1×)"), checked=self.state_shown)
        m.sep()
        m.command("shell.screening", TX.tr("Leave full-screen playback"))
        m.exec(at)

    def eventFilter(self, obj, e):
        if obj is self.picture and e.type() == QtCore.QEvent.Type.ContextMenu:
            self.menu(e.globalPos())
            return True
        return False

    def contextMenuEvent(self, e):
        self.menu(e.globalPos())

    def closeEvent(self, e):
        if self.shell.screening is self:
            self.shell.screening = None
            self.picture.detach()
            body = self.body()
            if body is not None:
                QtCore.QTimer.singleShot(0, body._attach)
        super().closeEvent(e)


def toggle(shell):
    if shell.screening is not None:
        s, shell.screening = shell.screening, None
        s.leave()
        return
    from . import buttons as B
    which = B.STATES.active if B.STATES.active in ("source", "record") else "record"
    shell.screening = Screening(shell, which)
    shell.screening.open()


@action("shell.screening", "Full-screen playback")
def screening(ctx):
    """The active monitor's picture alone on the whole screen, black around it; J K L,
    Space, the arrows and the marks still work. Esc or this again comes back."""
    toggle(ctx.shell)


@action("shell.screening_timecode", "Timecode in full-screen playback")
def screening_timecode(ctx, shown=None):
    """Show or hide the timecode under the picture in full-screen playback (kept for
    next time)."""
    sh = ctx.shell
    on = (sh.engine.preferences(TIMECODE).get(TIMECODE) is False) if shown is None else bool(shown)
    sh.engine.set_preference(TIMECODE, on)
    if sh.screening is not None:
        sh.screening.show_timecode(on)


@action("shell.screening_play_state", "Play state in full-screen playback")
def screening_play_state(ctx, shown=None):
    """Show or hide how the picture plays (▶ 1×, ◀ 2×, ❚❚ still) beside the timecode in
    full-screen playback (kept for next time)."""
    sh = ctx.shell
    on = (sh.engine.preferences(PLAY_STATE).get(PLAY_STATE) is False) if shown is None else bool(shown)
    sh.engine.set_preference(PLAY_STATE, on)
    if sh.screening is not None:
        sh.screening.show_play_state(on)


def screen_choices():
    """[(name, label)]: "" for the screen editbrain's window is on, then each screen."""
    out = [("", TX.tr("The screen editbrain is on"))]
    for s in QtGui.QGuiApplication.screens():
        model = " ".join(x for x in (s.manufacturer(), s.model()) if x).strip()
        g = s.geometry()
        out.append((s.name(), f"{s.name()}{' · ' + model if model else ''} ({g.width()}x{g.height()})"))
    return out


def chosen_screen(shell):
    """(the QScreen full-screen playback goes on, the name chosen if it isn't plugged in
    else "")."""
    own = (shell.windows[0].screen() if shell.windows else None) or QtGui.QGuiApplication.primaryScreen()
    name = shell.engine.preferences(SCREEN).get(SCREEN) or ""
    if not name:
        return own, ""
    s = next((s for s in QtGui.QGuiApplication.screens() if s.name() == name), None)
    return (s, "") if s is not None else (own, name)


@action("shell.screening_screen", "Full-screen playback on: choose the screen")
def screening_screen(ctx, name=None):
    """The screen full-screen playback plays on, by name ("" the one editbrain's window is
    on); with no name, the next screen. Kept for next time; while it is up, it moves there."""
    sh = ctx.shell
    names = [n for n, _ in screen_choices()]
    now = sh.engine.preferences(SCREEN).get(SCREEN) or ""
    if name is None:
        name = names[(names.index(now) + 1) % len(names)] if now in names else ""
    if name and name not in names:
        raise RuntimeError(TX.tr("no screen named {name}", name=name))
    sh.engine.set_preference(SCREEN, name)
    label = dict(screen_choices()).get(name, name)
    sh.say(TX.tr("Full-screen playback on {screen}", screen=label[0].lower() + label[1:] if not name else label))
    if sh.screening is not None and getattr(sh.screening, "screen_name", None) != chosen_screen(sh)[0].name():
        toggle(sh)
        toggle(sh)
    return name


def checked(shell, key=TIMECODE):
    return shell.engine.preferences(key).get(key) is not False
